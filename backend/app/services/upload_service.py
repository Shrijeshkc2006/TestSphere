"""
ZIP upload processing service.

Security measures:
- Path-traversal protection: reject any member whose resolved path escapes the extract root.
- File-size limit: refuse archives larger than MAX_UPLOAD_SIZE_MB.
- Content validation: only allow safe file extensions inside the archive.
- SHA-256 content hash for deduplication and integrity.
- Archive bomb protection: limit total uncompressed size.
"""
import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, Any, Optional, List

import aiofiles
import structlog

from app.config import settings

log = structlog.get_logger()

# Max total uncompressed size allowed (500 MB)
_MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024
_MAX_MEMBER_BYTES = 50 * 1024 * 1024
_MAX_COMPRESSION_RATIO = 120

# Heavy vendor/build directories skipped during extraction so user ZIPs analyze cleanly
_SKIP_EXTRACTION_DIRS = {
    "node_modules", ".git", "__pycache__", ".venv", "venv",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "__MACOSX",
}

# Dangerous executable/binary extensions that must never be treated as source code
_DANGEROUS_EXTENSIONS = {
    ".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".ps1",
    ".msi", ".com", ".scr", ".jar", ".war", ".pyc", ".pyo",
}

# Extensions and exact filenames allowed inside uploaded source archives
_SAFE_EXTENSIONS = {
    # JS / TS / Frontend frameworks
    ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte", ".astro",
    # Python / Backend
    ".py", ".pyi",
    # Config / Data / DB / Schema
    ".json", ".jsonc", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf",
    ".sql", ".prisma", ".graphql", ".gql", ".sh", ".dockerfile",
    # Web templates & styles
    ".html", ".htm", ".css", ".scss", ".sass", ".less",
    # Images / SVG / WebAssembly
    ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".wasm",
    # Docs & env templates
    ".md", ".mdx", ".txt", ".rst",
    ".env.example", ".env.sample", ".env.template",
    ".env.local.example", ".env.development.example",
    ".gitignore", ".eslintrc", ".prettierrc", ".babelrc",
    ".nvmrc", ".node-version", ".python-version", ".dockerignore",
    # Manifest & lock filenames
    "package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml",
    "requirements.txt", "pyproject.toml", "setup.py", "setup.cfg",
    "pipfile", "pipfile.lock", "poetry.lock", "uv.lock",
    "dockerfile", "readme", "license",
}

# JS/TS & Python framework detection patterns
_JS_FRAMEWORK_PATTERNS = [
    (r'"react"|"react-dom"', "React"),
    (r'"next"', "Next.js"),
    (r'"nuxt"', "Nuxt"),
    (r'"vue"', "Vue"),
    (r'"@angular/core"', "Angular"),
    (r'"svelte"', "Svelte"),
    (r'"astro"', "Astro"),
    (r'"remix"', "Remix"),
    (r'"gatsby"', "Gatsby"),
    (r'"vite"', "Vite"),
    (r'"express"', "Express"),
    (r'"fastify"', "Fastify"),
    (r'"@nestjs/core"', "NestJS"),
    (r'"prisma"|"@prisma/client"', "Prisma"),
]

_PY_FRAMEWORK_PATTERNS = [
    (r'(?i)\bfastapi\b', "FastAPI"),
    (r'(?i)\bdjango\b', "Django"),
    (r'(?i)\bflask\b', "Flask"),
    (r'(?i)\bsqlalchemy\b', "SQLAlchemy"),
]


def _is_secret_env_file(member_name: str) -> bool:
    """Return True if member is a .env file that could hold live secrets."""
    basename = Path(member_name.replace("\\", "/")).name.lower()
    if not basename.startswith(".env"):
        return False
    if basename.endswith((".example", ".sample", ".template", ".dist")):
        return False
    return True


def _should_skip_member_dir(member_name: str) -> bool:
    parts = [p for p in member_name.replace("\\", "/").split("/") if p]
    return any(part in _SKIP_EXTRACTION_DIRS or part.lower() == "__macosx" for part in parts[:-1])


def normalize_project_root(extract_root: Path) -> Path:
    """
    Unwrap up to two single-folder archive wrappers (e.g. `my-app/package.json`
    or `repo-main/project/backend/main.py`) while keeping flat archives untouched.
    """
    current = extract_root
    for _ in range(2):
        try:
            children = [
                c for c in current.iterdir()
                if c.name != "__MACOSX" and not c.name.startswith("._")
            ]
        except OSError:
            break
        dirs = [c for c in children if c.is_dir()]
        files = [c for c in children if c.is_file()]
        if len(dirs) == 1 and len(files) == 0:
            current = dirs[0]
        else:
            break
    return current


def _safe_extract_path(member_name: str, extract_root: Path) -> Optional[Path]:
    """Return the safe extraction path or None if it would escape extract_root."""
    if "\x00" in member_name:
        return None
    safe_name = member_name.replace("\\", "/")
    # Reject absolute paths, Windows drive letters, or UNC paths
    if safe_name.startswith("/") or re.match(r"^[A-Za-z]:", safe_name):
        return None
    target = (extract_root / safe_name).resolve()
    try:
        target.relative_to(extract_root.resolve())
    except ValueError:
        return None
    return target


def _compute_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_safe_extension(name: str) -> bool:
    p = Path(name.replace("\\", "/"))
    base_lower = p.name.lower()
    suffix = p.suffix.lower()
    if base_lower in _SAFE_EXTENSIONS or suffix in _SAFE_EXTENSIONS:
        return True
    # Handle compound extensions like .env.example or Dockerfile.dev
    if base_lower.startswith("dockerfile") or base_lower.endswith((".example", ".sample", ".template")):
        if base_lower.startswith(".env"):
            return True
    if base_lower.startswith("readme") and (not suffix or suffix in {".md", ".txt", ".rst"}):
        return True
    return False


def _detect_framework(pkg_json_content: str) -> Optional[str]:
    for pattern, framework in _JS_FRAMEWORK_PATTERNS:
        if re.search(pattern, pkg_json_content):
            return framework
    return None


def _detect_frameworks_from_root(project_root: Path) -> List[str]:
    found: List[str] = []

    def _add(label: str) -> None:
        if label not in found:
            found.append(label)

    for pkg_path in sorted(project_root.rglob("package.json"), key=lambda p: len(p.parts)):
        if any(part in _SKIP_EXTRACTION_DIRS for part in pkg_path.parts):
            continue
        content = pkg_path.read_text(encoding="utf-8", errors="replace")
        for pattern, framework in _JS_FRAMEWORK_PATTERNS:
            if re.search(pattern, content):
                _add(framework)

    for manifest_name in ("requirements.txt", "pyproject.toml", "Pipfile"):
        for py_manifest in sorted(project_root.rglob(manifest_name), key=lambda p: len(p.parts)):
            if any(part in _SKIP_EXTRACTION_DIRS for part in py_manifest.parts):
                continue
            content = py_manifest.read_text(encoding="utf-8", errors="replace")
            for pattern, framework in _PY_FRAMEWORK_PATTERNS:
                if re.search(pattern, content):
                    _add(framework)

    return found


def _detect_package_manager(file_list: List[str]) -> str:
    names = {Path(f.replace("\\", "/")).name.lower() for f in file_list}
    if "pnpm-lock.yaml" in names:
        return "pnpm"
    if "yarn.lock" in names:
        return "yarn"
    if "package-lock.json" in names or "package.json" in names:
        return "npm"
    if "poetry.lock" in names:
        return "poetry"
    if "uv.lock" in names:
        return "uv"
    if "requirements.txt" in names or "pyproject.toml" in names or "pipfile" in names:
        return "pip"
    return "npm"


def _extract_scripts(pkg_json_content: str) -> Dict[str, str]:
    try:
        data = json.loads(pkg_json_content)
        scripts = data.get("scripts", {})
        return {k: v for k, v in scripts.items() if isinstance(v, str)}
    except (json.JSONDecodeError, AttributeError):
        return {}


def _build_file_tree_summary(extract_root: Path, max_depth: int = 4) -> Dict[str, Any]:
    """Return a compact nested dict of the file tree, depth-limited."""
    def _walk(path: Path, depth: int) -> Any:
        if depth == 0:
            return "..."
        if path.is_file():
            return path.stat().st_size
        result = {}
        try:
            for child in sorted(path.iterdir()):
                if child.name.startswith(".") and not child.name.lower().startswith(".env.") and child.name not in (".gitignore",):
                    continue
                if child.name in ("node_modules", ".git", "dist", "build", ".next", ".nuxt", "__pycache__", ".venv", "venv"):
                    result[child.name] = "[skipped]"
                    continue
                result[child.name] = _walk(child, depth - 1)
        except PermissionError:
            pass
        return result

    return _walk(extract_root, max_depth)


def safe_extract_archive(file_path: str, extract_root: Path) -> Dict[str, Any]:
    """
    Safely inspect and extract a ZIP archive into `extract_root`.
    Enforces path-traversal protection, archive-bomb guards, secret .env non-extraction,
    and empty/unsupported content validation.
    """
    errors: List[str] = []
    warnings: List[str] = []
    all_members: List[str] = []
    extracted_files: List[Path] = []
    redacted_env_files: List[str] = []
    skipped_files: List[str] = []
    dangerous_files: List[str] = []

    if not os.path.exists(file_path):
        return {
            "valid": False,
            "errors": ["Uploaded archive file is missing on disk."],
            "warnings": [],
            "project_root": extract_root,
            "all_members": [],
            "extracted_files": [],
            "redacted_env_files": [],
            "skipped_files": [],
            "dangerous_files": [],
        }

    if not zipfile.is_zipfile(file_path):
        return {
            "valid": False,
            "errors": ["File is not a valid ZIP archive or archive header is corrupted."],
            "warnings": [],
            "project_root": extract_root,
            "all_members": [],
            "extracted_files": [],
            "redacted_env_files": [],
            "skipped_files": [],
            "dangerous_files": [],
        }

    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            members = zf.infolist()
            file_members = [m for m in members if not m.is_dir()]
            if not file_members:
                return {
                    "valid": False,
                    "errors": ["ZIP archive is empty (contains no files)."],
                    "warnings": [],
                    "project_root": extract_root,
                    "all_members": [],
                    "extracted_files": [],
                    "redacted_env_files": [],
                    "skipped_files": [],
                    "dangerous_files": [],
                }

            total_uncompressed = sum(max(0, m.file_size) for m in file_members)
            if total_uncompressed > _MAX_UNCOMPRESSED_BYTES:
                return {
                    "valid": False,
                    "errors": [
                        f"Archive uncompressed content exceeds 500 MB limit ({total_uncompressed // (1024 * 1024)} MB)."
                    ],
                    "warnings": [],
                    "project_root": extract_root,
                    "all_members": [m.filename for m in file_members],
                    "extracted_files": [],
                    "redacted_env_files": [],
                    "skipped_files": [],
                    "dangerous_files": [],
                }

            for member in file_members:
                name = member.filename
                all_members.append(name)

                # Guard against symlinks inside ZIP (Unix mode bits 0xA000)
                if (member.external_attr >> 16) & 0o170000 == 0o120000:
                    errors.append(f"Rejected symlink archive entry: {name!r}")
                    continue

                if _should_skip_member_dir(name):
                    continue

                safe_path = _safe_extract_path(name, extract_root)
                if safe_path is None:
                    errors.append(f"Rejected member with unsafe path: {name!r}")
                    continue

                # Never extract or read secret .env files — record filename only
                if _is_secret_env_file(name):
                    redacted_env_files.append(name.replace("\\", "/"))
                    continue

                suffix = Path(name.replace("\\", "/")).suffix.lower()
                if suffix in _DANGEROUS_EXTENSIONS:
                    dangerous_files.append(name.replace("\\", "/"))
                    continue

                if not _is_safe_extension(name):
                    skipped_files.append(name.replace("\\", "/"))
                    log.debug("upload.skipped_extension", name=name)
                    continue

                if member.file_size > _MAX_MEMBER_BYTES:
                    warnings.append(f"Skipped oversized file (>50 MB): {name}")
                    continue

                if member.compress_size > 0 and member.file_size > 10 * 1024 * 1024:
                    ratio = member.file_size / max(1, member.compress_size)
                    if ratio > _MAX_COMPRESSION_RATIO:
                        errors.append(f"Rejected suspicious high-ratio entry: {name!r}")
                        continue

                safe_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(safe_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                extracted_files.append(safe_path)
    except (zipfile.BadZipFile, RuntimeError, OSError) as exc:
        log.exception("upload.processing_error", error=str(exc))
        errors.append(f"Corrupted or unreadable ZIP archive: {exc}")

    if not errors and len(extracted_files) == 0:
        if dangerous_files:
            errors.append(
                f"Archive contains unsupported/executable files ({', '.join(dangerous_files[:3])}) and no valid source code."
            )
        else:
            errors.append("ZIP archive contains no supported source code or project configuration files.")

    if dangerous_files and not errors:
        warnings.append(
            f"Skipped {len(dangerous_files)} binary/executable file(s): {', '.join(dangerous_files[:5])}"
        )
    if skipped_files:
        warnings.append(f"Skipped {len(skipped_files)} unrecognized/non-source file(s).")

    project_root = normalize_project_root(extract_root)
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "project_root": project_root,
        "all_members": all_members,
        "extracted_files": extracted_files,
        "redacted_env_files": redacted_env_files,
        "skipped_files": skipped_files,
        "dangerous_files": dangerous_files,
    }


async def process_upload(
    file_path: str,
    original_filename: str,
    file_size: int,
) -> Dict[str, Any]:
    """
    Validate and analyse a ZIP archive.

    Returns a dict with:
        content_hash, framework, package_manager, detected_scripts,
        file_tree_summary, validation_status ("valid" | "invalid"),
        validation_errors (list of strings), stored_path
    """
    if file_size <= 0:
        return {
            "validation_status": "invalid",
            "validation_errors": ["Uploaded file is empty (0 bytes)."],
            "content_hash": "",
            "framework": None,
            "package_manager": None,
            "detected_scripts": None,
            "file_tree_summary": None,
            "stored_path": file_path,
        }

    # 1. Size check
    if file_size > settings.MAX_UPLOAD_SIZE_BYTES:
        return {
            "validation_status": "invalid",
            "validation_errors": [f"File exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit"],
            "content_hash": "",
            "framework": None,
            "package_manager": None,
            "detected_scripts": None,
            "file_tree_summary": None,
            "stored_path": file_path,
        }

    # 2. Compute hash
    content_hash = _compute_sha256(file_path)

    extract_root = Path(tempfile.mkdtemp(prefix="ts_upload_"))
    framework: Optional[str] = None
    package_manager: Optional[str] = None
    detected_scripts: Dict[str, str] = {}
    file_tree_summary: Dict[str, Any] = {}
    errors: List[str] = []

    try:
        extraction = safe_extract_archive(file_path, extract_root)
        errors.extend(extraction["errors"])
        project_root = extraction["project_root"]
        all_members = extraction["all_members"]

        if all_members:
            package_manager = _detect_package_manager(all_members)

        if extraction["valid"]:
            frameworks = _detect_frameworks_from_root(project_root)
            if frameworks:
                framework = " + ".join(frameworks[:3])

            pkg_paths = [
                p for p in sorted(project_root.rglob("package.json"), key=lambda p: len(p.parts))
                if not any(part in _SKIP_EXTRACTION_DIRS for part in p.parts)
            ]
            for pkg_path in pkg_paths:
                pkg_content = pkg_path.read_text(encoding="utf-8", errors="replace")
                scripts = _extract_scripts(pkg_content)
                prefix = "" if pkg_path.parent == project_root else f"{pkg_path.parent.relative_to(project_root).as_posix()}:"
                for k, v in scripts.items():
                    detected_scripts[f"{prefix}{k}"] = v

            file_tree_summary = _build_file_tree_summary(project_root)
    finally:
        shutil.rmtree(extract_root, ignore_errors=True)

    validation_status = "valid" if not errors else "invalid"
    return {
        "validation_status": validation_status,
        "validation_errors": errors if errors else None,
        "content_hash": content_hash,
        "framework": framework,
        "package_manager": package_manager,
        "detected_scripts": detected_scripts or None,
        "file_tree_summary": file_tree_summary or None,
        "stored_path": file_path,
    }
