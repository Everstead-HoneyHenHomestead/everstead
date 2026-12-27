# Third-party notices

Everstead is licensed under the GNU General Public License, version 3 or later.
It includes or uses the following third-party works, each under its own licence.
The Debian package's copyright file (/usr/share/doc/everstead/copyright) lists
every bundled library with the licence read from its own metadata.

## Plain-language search (since 0.6.26)

- **all-MiniLM-L6-v2**, a sentence-embedding model by the sentence-transformers
  project (Nils Reimers and contributors), based on Microsoft's MiniLM.
  Licence: Apache License 2.0.
  Source: https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2
  (commit 1110a243fdf4706b3f48f1d95db1a4f5529b4d41; file
  onnx/model_quint8_avx2.onnx and tokenizer.json).
  Installed in /opt/everstead/models/all-MiniLM-L6-v2 with its model card.
  The full licence text is in /usr/share/common-licenses/Apache-2.0.
- **ONNX Runtime** (onnxruntime), Microsoft. MIT licence.
- **Hugging Face Tokenizers** (tokenizers). Apache License 2.0.
- **Protocol Buffers** (protobuf), Google. BSD 3-Clause licence.
- **FlatBuffers** (flatbuffers), Google. Apache License 2.0.
- **packaging**, the Python Packaging Authority. Apache License 2.0 or BSD 2-Clause.
- **NumPy** comes from your system's python3-numpy package (BSD 3-Clause).

## Everything else

- Qt and Qt for Python (PySide6, shiboken6): LGPL-3.0.
- pykeepass: GPL-3.0. cryptography: Apache-2.0 or BSD-3-Clause. argon2-cffi,
  jeepney, construct, pyotp, cffi, zipp: MIT. secretstorage, lxml, pycparser:
  BSD-3-Clause. pycryptodomex: BSD-2-Clause and public domain.
  importlib_metadata, lazy-importer: Apache-2.0.
- Mulish font: SIL Open Font License 1.1.
