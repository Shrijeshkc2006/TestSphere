import { Link } from "react-router-dom";
import { Orbit } from "lucide-react";
export default function AuthArtwork() {
  return (
    <Link to="/" className="workspace-brand auth-brand">
      <Orbit size={23} />
      TestSphere
    </Link>
  );
}
