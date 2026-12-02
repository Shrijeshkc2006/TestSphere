import { useEffect, useState } from "react";
import { Download, Image as ImageIcon } from "lucide-react";
import { artifactsApi } from "../api/client";

export default function ArtifactControl({ artifact }) {
  const [image, setImage] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");
  useEffect(
    () => () => {
      if (image) URL.revokeObjectURL(image);
    },
    [image],
  );
  async function open(preview) {
    if (preview && image) {
      setImage("");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const blob = await artifactsApi.download(artifact.id);
      const url = URL.createObjectURL(blob);
      if (preview) {
        setImage(url);
      } else {
        const link = document.createElement("a");
        link.href = url;
        link.download = artifact.filename;
        link.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="artifact-control">
      <strong>{artifact.filename}</strong>
      <small>
        {artifact.kind.replaceAll("_", " ")}
        {artifact.file_size != null &&
          " · " + Math.ceil(artifact.file_size / 1024) + " KB"}
      </small>
      <div>
        {artifact.kind === "screenshot" && (
          <button disabled={busy} onClick={() => open(true)}>
            <ImageIcon size={14} /> {image ? "Hide" : "Preview"}
          </button>
        )}
        <button disabled={busy} onClick={() => open(false)}>
          <Download size={14} /> Download
        </button>
      </div>
      {image && (
        <img src={image} alt={"Captured screenshot " + artifact.filename} />
      )}
      {error && <span role="alert">{error}</span>}
    </div>
  );
}
