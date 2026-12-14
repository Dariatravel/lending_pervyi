export async function appendPublishedCrmMedia() {
    const path = window.location.pathname.replace(/\/?$/, "/");
    if (!/^\/(hotels|kvartira)\/[a-z\d-]+\/$/.test(path)) return;
    const main = document.querySelector(".hotel-site-concept");
    const anchor = main?.querySelector(".media-group-frame, .media-grid, .hotel-site-concept__detail-main");
    if (!anchor) return;
    const base = "https://storage.yandexcloud.net/abhazbereg-media/";
    try {
      const response = await fetch(base + "media/crm-catalog/v1" + path.slice(0, -1) + ".json");
      if (!response.ok) return;
      const items = await response.json();
      if (!Array.isArray(items)) return;
      const existing = new Set(Array.from(main.querySelectorAll("[data-crm-media-id]"), node => node.dataset.crmMediaId));
      const section = document.createElement("section");
      const grid = document.createElement("div");
      grid.className = "media-grid";
      for (const item of items) {
        if (existing.has(item.id) || !/^media\/photobank\/[\da-f-]{36}\/web-v1\/[\da-f]{64}\.(webp|webm)$/.test(item.key)) continue;
        const url = base + item.key;
        const figure = document.createElement("figure");
        if (item.kind === "photo" && item.key.endsWith(".webp")) {
          const image = document.createElement("img");
          image.src = url;
          image.loading = "lazy";
          image.decoding = "async";
          image.alt = "Фото объекта";
          figure.append(image);
        } else if (item.kind === "video" && item.key.endsWith(".webm")) {
          const button = document.createElement("button");
          button.type = "button";
          button.textContent = "Смотреть видео";
          button.addEventListener("click", () => {
            const video = document.createElement("video");
            video.controls = true;
            video.playsInline = true;
            video.preload = "none";
            video.src = url;
            button.replaceWith(video);
            video.play().catch(() => {});
          }, { once: true });
          figure.append(button);
        } else {
          continue;
        }
        figure.dataset.crmMediaId = item.id;
        grid.append(figure);
      }
      if (!grid.childElementCount) return;
      const heading = document.createElement("h2");
      heading.textContent = "Фото и видео отеля";
      section.append(heading, grid);
      if (anchor.classList.contains("hotel-site-concept__detail-main")) anchor.prepend(section);
      else anchor.after(section);
    } catch (error) {
      console.warn("Не удалось загрузить дополнительные фото и видео", error);
    }
  }

export function openVirtualTour(btn) {
    const wrap = btn.closest(".virtual-tour");
    if (!wrap || wrap.dataset.loaded) return;
    const url = wrap.getAttribute("data-tour-url");
    if (!url) return;
    wrap.dataset.loaded = "1";
    const frame = document.createElement("iframe");
    frame.src = url;
    frame.className = "virtual-tour__frame";
    frame.title = wrap.getAttribute("data-tour-title") || "Виртуальный 3D-тур";
    frame.loading = "lazy";
    frame.setAttribute("allow", "fullscreen; gyroscope; accelerometer; xr-spatial-tracking");
    frame.setAttribute("allowfullscreen", "");
    wrap.innerHTML = "";
    wrap.appendChild(frame);
}
