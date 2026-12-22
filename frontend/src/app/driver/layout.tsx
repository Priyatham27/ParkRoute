import Driver from "./Driver";
import "./driver.css";
export const metadata = { title: "ParkRoute | Driver" };
export const viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <>
      <Driver />
      {children}
    </>
  );
}
import "../../workspace.css";
