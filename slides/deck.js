// Inlines the generated figures, adds the running header, starts reveal.js.

for (const el of document.querySelectorAll("[data-fig]")) {
  const svg = window.FIGURES && window.FIGURES[el.dataset.fig];
  el.innerHTML = svg || `<p style="color:red">missing figure ${el.dataset.fig}</p>`;
}

const sections = document.querySelectorAll(".reveal .slides > section");
sections.forEach((section, i) => {
  const label = section.dataset.label;
  if (!label || label === "none") return;
  const hdr = document.createElement("div");
  hdr.className = "hdr";
  hdr.innerHTML = `<span class="lbl"></span><span class="num">${String(i).padStart(3, "0")}</span>`;
  hdr.querySelector(".lbl").textContent = label;
  section.prepend(hdr);
});

Reveal.initialize({
  width: 1366,
  height: 768,
  margin: 0,
  center: false,
  controls: false,
  progress: true,
  hash: true,
  transition: "fade",
  transitionSpeed: "fast",
  backgroundTransition: "fade",
  plugins: [RevealNotes],
});
