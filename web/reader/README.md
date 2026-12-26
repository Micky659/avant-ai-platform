# Avant reader page

One HTML file for the person who receives a report. It checks that the file is the sealed version, draws random sentences,
shows each one beside its passage and says what the result proves. It works offline and contacts nothing.

1. Download [avant-reader.html](avant-reader.html) from here, not from the author of the report.
2. Compare its fingerprint with this one (SHA-256, version 2.0.0):

   ```
   0b39a5ded657c2e46006d3de41b953285a27f19022da45fd9def380e29329942
   ```

   Windows: `certutil -hashfile avant-reader.html SHA256`. Mac: `shasum -a 256 avant-reader.html`. Linux: `sha256sum avant-reader.html`.
3. Open it in a browser and drop in the ZIP you received, or the report and `claim-record.json`.

A clean draw shows that the sources probably back these sentences. It does not show that the sources are right or that the
recommendation is wise. The rule for the next step is a floor: a long report in which one sentence in ten is unbacked still
passes in 48 of 100 cases.

The page is put together from [`src/`](src) by `python scripts/build_reader.py`. The same steps give the same file, so you can
compare the fingerprint yourself. The hashing, the draw and the sentence splitting are tested against the Python code in
`tests/test_reader_parity.py`.
