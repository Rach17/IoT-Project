// The report's look: the same identity as the talk (blue #1734CE, DM Sans, Archivo Expanded).
// Compile from the repository root so figures, screenshots and results resolve:
//   typst compile --root . --font-path report/fonts report/main.typ

#let blue = rgb("#1734CE")
#let ink = rgb("#16182B")
#let muted = rgb("#6B6F85")
#let soft = rgb("#E6E9FA")
#let dark = rgb("#202020")

#let sans = ("DM Sans 9pt", "Helvetica Neue", "Helvetica")
#let display = ("Archivo", "Helvetica Neue")

// A three-digit page number, as in the deck ("016").
#let pagenum(n) = {
  let s = str(n)
  while s.len() < 3 { s = "0" + s }
  s
}

// The deck's numbered square.
#let numsq(n, size: 18pt, fill: blue, color: white) = box(
  width: size,
  height: size,
  fill: fill,
  align(center + horizon, text(font: display, weight: 800, size: size * 0.42, fill: color, n)),
)

// A rounded label, like the deck's pills.
#let pill(body, filled: false) = box(
  inset: (x: 7pt, y: 3pt),
  radius: 20pt,
  stroke: 0.8pt + blue,
  fill: if filled { blue } else { soft },
  text(size: 8.5pt, weight: 600, fill: if filled { white } else { ink }, body),
)

// A short callout with a blue rule.
#let note(title, body) = block(
  width: 100%,
  inset: (left: 12pt, rest: 9pt),
  stroke: (left: 2.5pt + blue),
  fill: soft,
  [#text(weight: 700, fill: blue, title) \ #body],
)

#let cover(title: "", subtitle: "", topic: "", application: "", team: (), supervisor: "", meta: ()) = {
  set page(fill: blue, margin: (x: 2.4cm, top: 2.4cm, bottom: 2.2cm), header: none, footer: none)
  set text(font: sans, fill: white)
  set par(justify: false)
  let faint = white.transparentize(30%)
  let rule = line(length: 100%, stroke: 0.6pt + white.transparentize(55%))
  let label(s) = text(size: 8.5pt, weight: 700, tracking: 1.4pt, fill: faint, upper(s))

  align(center)[
    #text(size: 11pt, weight: 700, tracking: 0.6pt, upper(meta.at(0, default: ""))) \
    #v(2pt)
    #text(size: 10pt, fill: faint, meta.at(1, default: "")) \
    #text(size: 10pt, fill: faint, meta.at(2, default: ""))
  ]
  v(10pt)
  rule
  v(1fr)
  align(center)[
    #label(meta.at(3, default: ""))
    #v(14pt)
    #text(font: display, weight: 800, size: 30pt, tracking: 0.4pt, upper(title))
    #v(10pt)
    #text(size: 15pt, weight: 500, subtitle)
  ]
  v(1fr)
  grid(
    columns: (1fr, 1fr),
    column-gutter: 1cm,
    [#label("Technical topic") \ #v(2pt) #text(size: 11pt, weight: 500, topic)],
    [#label("Assigned application") \ #v(2pt) #text(size: 11pt, weight: 500, application)],
  )
  v(1cm)
  rule
  v(10pt)
  grid(
    columns: (1.5fr, 1fr),
    column-gutter: 1cm,
    [
      #label("Presented by")
      #v(4pt)
      #grid(columns: 2, column-gutter: 14pt, row-gutter: 6pt, ..team.map(n => text(size: 10.5pt, weight: 600, n)))
    ],
    [
      #label("Supervised by")
      #v(4pt)
      #text(size: 10.5pt, weight: 600, supervisor)
    ],
  )
  v(14pt)
  rule
  v(8pt)
  align(center, text(size: 10pt, fill: faint, meta.slice(4).join("  ·  ")))
  pagebreak()
}

#let report(short-title: "", body) = {
  set document(title: short-title)
  set page(
    paper: "a4",
    margin: (top: 2.3cm, bottom: 2cm, x: 2cm),
    header: context {
      let n = counter(page).get().first()
      set text(size: 8.5pt)
      grid(
        columns: (1fr, auto),
        text(fill: muted, short-title), text(font: display, weight: 800, fill: ink, pagenum(n)),
      )
    },
  )
  set text(font: sans, size: 10pt, fill: ink, lang: "en")
  set par(justify: true, leading: 0.62em, spacing: 0.95em)
  show raw: set text(font: ("JetBrainsMono NF", "Menlo"), size: 8.8pt)
  show raw.where(block: false): box.with(fill: soft, inset: (x: 2.5pt, y: 0pt), outset: (y: 2.5pt), radius: 2pt)
  show raw.where(block: true): block.with(fill: soft, inset: 9pt, radius: 6pt, width: 100%)
  show link: set text(fill: blue)

  set heading(numbering: "1.1")
  show heading.where(level: 1): it => {
    v(18pt, weak: true)
    let title = text(
      font: display,
      weight: 800,
      size: 17pt,
      fill: blue,
      tracking: 0.3pt,
      top-edge: "cap-height",
      bottom-edge: "baseline",
      upper(it.body),
    )
    block(sticky: true, below: 12pt, if it.numbering != none {
      grid(
        columns: (auto, 1fr),
        column-gutter: 10pt,
        align: horizon,
        numsq(counter(heading).display("1"), size: 24pt), title,
      )
    } else { title })
  }
  show heading.where(level: 2): it => {
    block(sticky: true, above: 14pt, below: 8pt, text(size: 12.5pt, weight: 700, fill: blue, [#counter(heading).display() #h(6pt) #it.body]))
  }
  show heading.where(level: 3): it => text(size: 11pt, weight: 700, fill: ink, it.body)

  set figure(gap: 6pt)
  set place(clearance: 12pt)
  show figure.caption: it => text(size: 9pt, fill: muted, [#text(weight: 700, fill: blue, it.supplement + " " + it.counter.display()) #h(4pt) #it.body])
  set table(stroke: (x, y) => (bottom: 0.5pt + rgb("#D5D9EE")), inset: (x: 6pt, y: 5pt))
  show table.cell.where(y: 0): set text(weight: 700, fill: blue)
  show table: set text(size: 9.2pt)

  set list(marker: text(fill: blue, "■"), indent: 4pt)
  set enum(numbering: n => text(fill: blue, weight: 700, str(n) + "."))

  body
}
