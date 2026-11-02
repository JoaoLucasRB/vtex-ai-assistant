function mount() {
  if (
    !location.pathname.startsWith("/admin") ||
    document.getElementById("catalog-ai-widget")
  )
    return;
  const host = document.createElement("div");
  host.id = "catalog-ai-widget";
  const shadow = host.attachShadow({ mode: "closed" });
  const button = document.createElement("button");
  button.textContent = "✦ VTEX Audit AI";
  button.setAttribute("aria-label", "Abrir assistente de catálogo");
  button.style.cssText =
    "position:fixed;right:22px;bottom:22px;z-index:2147483647;padding:13px 19px;border:0;border-radius:28px;background:#087e73;color:white;font:600 14px system-ui;box-shadow:0 4px 18px #0003;cursor:pointer";
  button.onclick = () => void chrome.runtime.sendMessage({ type: "open" });
  shadow.append(button);
  document.documentElement.append(host);
}
mount();
new MutationObserver(mount).observe(document.documentElement, {
  childList: true,
});
