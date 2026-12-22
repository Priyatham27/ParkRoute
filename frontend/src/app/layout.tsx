import "./globals.css";
import "leaflet/dist/leaflet.css";
export const metadata = { title: "ParkRoute | Dispatch console" };
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
