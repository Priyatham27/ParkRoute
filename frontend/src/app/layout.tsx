import "./globals.css";
import "leaflet/dist/leaflet.css";
export const metadata = { title: "ParkRoute | Dispatch console" };
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <head>
        <script
          dangerouslySetInnerHTML={{
            __html: `try{const mode=localStorage.getItem("parkroute.theme");document.documentElement.dataset.theme=mode==="light"||(mode==="system"&&matchMedia("(prefers-color-scheme: light)").matches)?"light":"dark"}catch{}`,
          }}
        />
      </head>
      <body>{children}</body>
    </html>
  );
}
