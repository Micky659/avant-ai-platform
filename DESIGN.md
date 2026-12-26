---
name: Avant AI Platform
description: A sentence on one sheet, its passage on another, and a drawn line between them.
colors:
  desk: "#E4EAED"
  line: "#7D919B"
  petrol: "#0A4A5E"
  petrol-deep: "#083D4E"
  ink: "#12262E"
  ink-soft: "#435963"
  paper: "#FFFFFF"
  source: "#DBE9F7"
  source-ink: "#122B42"
  mark: "#FFE14D"
  red: "#B9201A"
  amber: "#8F4A00"
typography:
  display:
    fontFamily: "Atkinson Hyperlegible Next, Segoe UI, sans-serif"
    fontSize: "3.7rem"
    fontWeight: 700
    lineHeight: 1.04
    letterSpacing: "-0.028em"
  headline:
    fontFamily: "Atkinson Hyperlegible Next, Segoe UI, sans-serif"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.2
  body:
    fontFamily: "Atkinson Hyperlegible Next, Segoe UI, sans-serif"
    fontSize: "1rem"
    fontWeight: 400
    lineHeight: 1.5
  document:
    fontFamily: "STIX Two, Georgia, serif"
    fontSize: "1.12rem"
    fontWeight: 400
    lineHeight: 1.55
rounded:
  sheet: "2px"
  control: "7px"
spacing:
  gap-s: "10px"
  gap-m: "20px"
  sheet: "30px"
components:
  button:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.control}"
    height: "42px"
    padding: "8px 16px"
  button-primary:
    backgroundColor: "{colors.petrol}"
    textColor: "{colors.paper}"
  button-mark:
    backgroundColor: "{colors.mark}"
    textColor: "{colors.ink}"
  sheet-report:
    backgroundColor: "{colors.paper}"
    textColor: "{colors.ink}"
    rounded: "{rounded.sheet}"
  sheet-source:
    backgroundColor: "{colors.source}"
    textColor: "{colors.source-ink}"
    rounded: "{rounded.sheet}"
---

# Design

## Overview

Avant puts a sentence next to the passage it rests on. The interface is a desk with two sheets of paper and a line drawn between
them. Everything else stays quiet. The tie line is the one expressive element, and it appears only where a sentence meets a passage.

Three kinds of paper carry the meaning, and they are never swapped:

- **White sheet:** the report.
- **Pale blue sheet:** a source.
- **Hatched sheet:** made up by a model. Simulated critics and scenarios sit on it.

## Colors

The desk is a cool grey, the brand field is petrol. The highlighter is for quotations in a source and for the first action on a page,
nothing else. Red means that a source says otherwise. Amber means "worth a look". There is no green: software never approves anything.
Every text pair reaches at least 4.5:1 on its own paper. `--ink-faint` is for the sentences around the selected one.

## Typography

The serif is a document speaking, the sans is Avant speaking. A sentence from a report or a source is always set in STIX Two, wherever it
appears. Buttons, labels and results are always Atkinson Hyperlegible Next. Its slashed zero is wanted, because figures decide most
checks. Monospace is for hashes only. Running text stays near 80 characters per line.

Sizes, in rem: 0.94 for notes, 1 for text, 1.06 for documents and lists, 1.16 and 1.25 for small headings, 1.5 and 1.75 for page headings.
Only the public pages go larger, with a fluid size for the headline. A new size needs a reason.

## Layout

The app has a petrol rail on the left and a workspace. The check workspace has three columns: findings, report, source. Below 960 px
they become steps. Reading pages use one column. Sheets of a pair have the same width and a gap wide enough for the line.

## Elevation & Depth

Only paper casts a shadow (`--sheet`). Panels, forms and lists lie flat on the desk and are divided by hairlines.

## Shapes

Paper has almost square corners (2 px). Controls have 7 px. Status marks are shapes first and colour second: a crossed equals sign for
"says otherwise", a diamond for "worth a look", two level lines for "no problem found", an open ring for "could not check".

## Components

- **Tie line** (`web/static/js/tie.js`): one line from the end of the sentence to the passage, redrawn on scroll, still under reduced motion.
- **Finding:** the difference in words first, the sentence second, the place third.
- **Squares:** one per drawn sentence in the reader page. Filled is backed, a hollow red square is not.
- **Note:** plain, warning or error. Says what happened and what to do.

## Do's and Don'ts

- Do write counts ("9 of 10"). Don't write a percentage below 30 cases.
- Do say "No problem found (by software only)". Don't use a tick or the word "verified" for a software result.
- Do name the kind of paper by its colour everywhere, including exports. Don't put a source on white.
- Don't add labels above headings, icon cards, gradients, arrows on links or dots between facts.
- Don't animate anything that does not answer an action, apart from the first line on the front page.
