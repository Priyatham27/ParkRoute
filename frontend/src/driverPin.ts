// Google Maps anchors the bottom centre of this element to the reported position.
export function driverPin(color: string, label = "", stale = false, offset = 0) {
  const pin = document.createElement("div");
  pin.className = "driver-location-pin";
  pin.style.color = "#2563eb";
  if (/^#(?:[0-9a-f]{3}|[0-9a-f]{6})$/i.test(color)) pin.style.color = color;

  const ns = "http://www.w3.org/2000/svg";
  const icon = document.createElementNS(ns, "svg");
  icon.style.cssText = "width:34px;height:44px";
  icon.setAttribute("viewBox", "0 0 34 44");
  icon.setAttribute("aria-hidden", "true");
  const body = document.createElementNS(ns, "path");
  body.setAttribute("d", "M17 42C14 38 2 26 2 17a15 15 0 1 1 30 0c0 9-12 21-15 25Z");
  body.setAttribute("fill", "currentColor");
  body.setAttribute("stroke", stale ? "#f59e0b" : "white");
  body.setAttribute("stroke-width", "2.5");
  const center = document.createElementNS(ns, "circle");
  center.setAttribute("cx", "17");
  center.setAttribute("cy", "17");
  center.setAttribute("r", "6");
  center.setAttribute("fill", "white");
  icon.append(body, center);
  if (label) {
    const tag = document.createElement("span");
    tag.textContent = label;
    pin.append(tag);
  }
  pin.append(icon);
  // Fan out drivers sharing a depot without changing their coordinates.
  if (offset) {
    pin.style.transform = "translate(" + offset + "px, -18px)";
    const leader = document.createElementNS(ns, "svg");
    leader.style.cssText = "position:absolute;top:100%;overflow:visible;pointer-events:none";
    leader.style.width = "2px";
    leader.style.height = "18px";
    const path = document.createElementNS(ns, "path");
    path.setAttribute("d", "M1 0L" + (1 - offset) + " 18");
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "2");
    leader.append(path);
    pin.append(leader);
  }
  return pin;
}
