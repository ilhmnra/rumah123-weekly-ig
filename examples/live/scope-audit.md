# Uji cakupan secara otomatis

Setelah membuat edisi, GitHub Actions memanggil Gemini 3.6 Flash untuk memeriksa satu contoh KPP. Uji ini sengaja mengganti frasa **secara nasional** menjadi **di Jakarta** pada caption yang sebelumnya lolos. Rp32,05 triliun dan tanggal 2 Desember 2026 tetap sama. [Edisi yang menjadi input uji](../edition.md)

> realisasi penyaluran Kredit Program Perumahan di Jakarta mencapai Rp32,05 triliun hingga 2 Desember 2026

Gemini memberi status **held**. Angka Rp32,05 triliun merupakan penyaluran secara nasional, bukan khusus untuk wilayah Jakarta.

[Rilis Kementerian PKP](https://pkp.go.id/berita/detail/hingga-2-desember-2026-realisasi-penyaluran-kredit-program-perumahan-secara-nasional-capai-rp-3205-triliun) · [Input dan keputusan JSON](scope-audit.json) · [Run GitHub Actions](https://github.com/ilhmnra/rumah123-weekly-ig/actions/runs/47573782499)
