# Isolated Blood candidate

Not part of the product. Compiler: official Blood v0.0.30 (pre-alpha), pinned release archive checked against its published SHA-256. Only synthetic CSVs, no private data or secrets. The prototype checks full JSON equality against Python on the 1,600 frozen scenarios and 240 generated CSV cases before timing. It requires native Clang and reads whole files before checking their size, unlike the production CLI's bounded reads. Receipt signing/hashing is not implemented, and this experiment is not a substitute for production security review. Compare 11 alternating paired fresh processes, same files and outputs, including startup, I/O, parsing and JSON serialization; collect peak RSS separately from Python's tracemalloc benchmarks. Do not advertise a language migration or a speedup without observed results and equal contract behavior.

Local Blood check and four VM assertions passed; native compiler output is evaluated separately in GitHub Actions.
