"use client";
import { useEffect, useState, useRef } from "react";
import { Moon, Sun, Monitor, QrCode, X, Copy, Download } from "lucide-react";
import { QRCodeCanvas } from "qrcode.react";

const themes = { dark: Moon, light: Sun, system: Monitor };
type Theme = keyof typeof themes;
export function useAppearance() {
  const [theme, select] = useState<Theme>("dark");
  const [light, setLight] = useState(false);
  useEffect(() => {
    const media = matchMedia("(prefers-color-scheme: light)");
    function sync() {
      const value = localStorage.getItem("parkroute.theme");
      const choice = value === "light" || value === "system" ? value : "dark";
      const bright = choice === "system" ? media.matches : choice === "light";
      document.documentElement.dataset.theme = bright ? "light" : "dark";
      setLight(bright);
      select(choice);
    }
    sync();
    media.addEventListener("change", sync);
    window.addEventListener("storage", sync);
    window.addEventListener("appearance", sync);
    return () => {
      media.removeEventListener("change", sync);
      window.removeEventListener("storage", sync);
      window.removeEventListener("appearance", sync);
    };
  }, []);
  function chooseTheme(choice: Theme) {
    localStorage.setItem("parkroute.theme", choice);
    window.dispatchEvent(new Event("appearance"));
  }
  return { theme, chooseTheme, light };
}

function destination(input: string) {
  try {
    const url = new URL(input);
    if (
      !["http:", "https:"].includes(url.protocol) ||
      url.username ||
      url.password ||
      url.search ||
      url.hash ||
      url.href.length > 1024
    )
      return "";
    if (
      /^(localhost\.?|.*\.localhost|127\..*|0\.0\.0\.0|\[::1\]|\[::\])$/i.test(
        url.hostname,
      )
    )
      return "";
    return url.href;
  } catch {
    return "";
  }
}

export function DisplayTools({
  theme,
  chooseTheme,
}: ReturnType<typeof useAppearance>) {
  const appearance = useRef<HTMLDialogElement>(null);
  const share = useRef<HTMLDialogElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [input, edit] = useState("");
  const [status, notify] = useState("");
  const url = destination(input.trim());
  const Icon = themes[theme];
  function show() {
    const address =
      destination(location.origin) ||
      localStorage.getItem("parkroute.jury") ||
      "";
    edit(address);
    notify("");
    share.current?.showModal();
  }
  function save() {
    if (url) localStorage.setItem("parkroute.jury", url);
  }
  async function copy() {
    try {
      await navigator.clipboard.writeText(url);
      notify("Link copied");
    } catch {
      notify("Select the address above and copy it manually.");
    }
  }
  function download() {
    if (!canvas.current) return;
    const a = document.createElement("a");
    a.href = canvas.current.toDataURL("image/png");
    a.download = "ParkRoute-judges.png";
    a.click();
  }
  return (
    <>
      <div className="display-tools">
        <button
          title={"Theme · " + theme}
          aria-label="Choose theme"
          onClick={() => appearance.current?.showModal()}
        >
          <Icon />
        </button>
        <button
          title="Share with judges"
          aria-label="Judge QR code"
          onClick={show}
        >
          <QrCode />
          <span>Judge QR</span>
        </button>
      </div>
      <dialog className="tool-dialog" aria-label="Appearance" ref={appearance}>
        <div className="bar">
          <h2>Appearance</h2>
          <button
            aria-label="Close appearance"
            onClick={() => appearance.current?.close()}
          >
            <X />
          </button>
        </div>
        <div className="theme-options">
          {(Object.keys(themes) as Theme[]).map((k) => {
            const Glyph = themes[k];
            return (
              <button
                key={k}
                aria-pressed={theme === k}
                onClick={() => {
                  chooseTheme(k);
                  appearance.current?.close();
                }}
              >
                <Glyph />
                {k}
              </button>
            );
          })}
        </div>
        <p>
          System follows this device’s appearance. Your choice is saved in this
          browser.
        </p>
      </dialog>
      <dialog
        ref={share}
        className="tool-dialog judge"
        aria-label="Share ParkRoute"
        onClose={save}
      >
        <div className="bar">
          <h2>
            <QrCode /> ParkRoute · Judge access
          </h2>
          <button aria-label="Close QR" onClick={() => share.current?.close()}>
            <X />
          </button>
        </div>
        {url ? (
          <>
            <strong>Scan to open ParkRoute</strong>
            <QRCodeCanvas
              ref={canvas}
              value={url}
              level="M"
              size={768}
              marginSize={4}
              title="ParkRoute dashboard QR code"
            />
          </>
        ) : (
          <p>
            Enter the deployed dashboard URL or a Wi-Fi address reachable from
            the judges’ phones. A localhost link only opens on this computer.
          </p>
        )}
        <label htmlFor="judge-url">Dashboard URL</label>
        <input
          id="judge-url"
          type="url"
          placeholder="https://your-project.vercel.app"
          autoComplete="off"
          spellCheck={false}
          value={input}
          onChange={(e) => {
            edit(e.target.value);
            notify("");
          }}
        />
        {input && !url && (
          <p role="alert">
            Use an HTTP or HTTPS address without credentials, query parameters
            or fragments.
          </p>
        )}
        {url && (
          <>
            <div className="share-actions">
              <button onClick={copy}>
                <Copy /> Copy link
              </button>
              <button className="primary" onClick={download}>
                <Download /> Save PNG
              </button>
            </div>
            <div role="status">{status}</div>
            <p>
              Public demo links give full dispatch access, including live locations. In private mode, keep the dispatcher key secret.
              Use Open Driver App for vehicle-scoped previews.
            </p>
          </>
        )}
      </dialog>
    </>
  );
}
