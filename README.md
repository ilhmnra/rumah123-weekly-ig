# Rumah123 Weekly IG Post Generator

This weekly editorial workflow turns recent property news into Indonesian Instagram posts for first-time homebuyers. Gemini extracts and reviews claims, writes the caption and slides, and chooses the visual composition. Python/Pillow renders four PNGs per approved post with the original campaign assets. GitHub Actions runs every Monday at 07.17 WIB and delivers up to two posts for editorial review.

| Start here | What you will find |
| --- | --- |
| [Generated Instagram post](examples/live/edition.md) | The original Indonesian caption, four Swiss/Bauhaus-inspired PNGs, and source evidence. The [verified run](https://github.com/ilhmnra/rumah123-weekly-ig/actions/runs/47609416361) produced eight PNGs across two posts. |
| [Workflow diagram](#workflow-diagram) | How a weekly edition moves from news collection to reviewed PNGs, with paths for held drafts and fallback layouts. |
| [Gemini design specification](examples/live/design.json) | The composition choices for the featured post and the fallback used when the selected number in a second post did not match the approved copy. |
| [Scope check](examples/live/scope-audit.md) | In a separate test, Gemini rejected a claim that assigned a national credit figure to Jakarta. |
| [Extraction prompt](prompts/extract.txt) · [Writing prompt](prompts/draft.txt) · [Review prompt](prompts/review.txt) · [Design prompt](prompts/design.txt) | The exact instructions for each stage. |
| [Visual system](assets/carousel/README.md) | The fixed campaign components and the composition choices Gemini can make. |
| [Offline replay](examples/edition.md) · [Recorded model responses](examples/recording.json) · [Editorial notes](examples/editorial-check.md) | Recorded inputs and the decision to hold a KPR draft after checking the full article. |

Run live memakai Gemini 3.6 Flash setelah gangguan layanan pada percobaan dengan 3.8 Flash. Edisi replay merekam respons ChatGPT atas berita aktual dan bisa diperiksa tanpa kredensial. [Run Gemini](https://github.com/ilhmnra/rumah123-weekly-ig/actions/runs/47573782499) · [Prompt edisi replay](https://github.com/ilhmnra/rumah123-weekly-ig/tree/79c4247/prompts)

## Workflow diagram

```mermaid
flowchart TD
    start["Monday 07.17 WIB or manual dispatch"] --> sources["Fetch and shortlist recent property news"]
    sources --> extract["Gemini extracts claims and source references"]
    extract --> evidence["Python verifies quotes, references, and numbers"]
    evidence --> write["Gemini drafts the caption and four slides"]
    write --> review{"Python validation and Gemini fact-check"}
    review -->|Held| held["Record the disputed claim and reason"]
    review -->|Ready for editor| design{"Gemini specifies the carousel composition"}
    design -->|Valid| render["Pillow renders four PNGs"]
    design -->|Invalid or unavailable| fallback["Log and use the fallback layout"]
    fallback --> render
    render --> report["Upload the edition, design record, and available PNGs"]
    held --> report
```

The separate scope test checks whether the reviewer flags a national figure recast as a Jakarta figure. Offline replay reruns the editorial decisions from recorded responses without an API key. [Scope test](examples/live/scope-audit.md) · [Replay instructions](#jalankan-replay)

## Cara kerja

1. Ambil judul, URL, tanggal publikasi, dan ringkasan pendek dari RSS detikProperti dan indeks Kementerian PKP. Normalisasikan waktu ke WIB, saring tujuh hari terakhir, lalu urutkan kandidat berdasarkan relevansi, waktu, dan URL. Sematkan ID sumber setelah menormalkan URL dan membuang duplikat.
2. Minta model memilih hingga dua peristiwa berbeda dan mengikat setiap fakta ke kutipan yang persis dari judul atau ringkasan. Kode mencocokkan kutipan, ID sumber, serta ekspresi angka dan satuan sebelum meneruskan fakta ke penulis.
3. Minta model menulis caption dan empat slide. Tiap bagian yang memuat klaim menyimpan ID faktanya. Kode memeriksa struktur, referensi, dan angka. Panggilan AI terpisah memeriksa makna klaim, cakupan, periode, dan implikasi. Draft yang gagal diberi status `held` beserta alasan.
4. Untuk draft berstatus `ready_for_editor`, minta Gemini memilih motif, posisi, skala, dan angka yang layak ditonjolkan. Simpan pilihannya di `design.json`. Model yang gagal merespons atau memberi pilihan di luar batas dicatat dan digantikan desain cadangan.
5. Render empat PNG 1080 × 1350 per post. Renderer menerapkan pilihan desain sambil menjaga lockup Rumah123 dan CTA tetap di posisinya. Editor menerima PNG, caption, dan jejak sumber.

Satu sumber yang gagal masih bisa menghasilkan edisi dari sumber lainnya. Edisi tanpa berita yang layak dan edisi ketika kedua sumber gagal punya status berbeda. Kegagalan API sementara dicoba ulang sekali. Respons yang tidak valid atau keputusan review yang tidak lengkap menahan draft.

## Jalankan replay

Gunakan Python 3.12 atau lebih baru. Replay dan renderer bisa berjalan tanpa API key. Paket Pillow diperlukan untuk render PNG dan tes carousel.

```sh
python -m pip install -r requirements-carousel.txt
python -m unittest discover -s tests -v
python -m weekly_ig replay --bundle examples/recording.json --out dist/replay
python tests/check_example.py
python -m weekly_ig render --edition examples/live/edition.json --design examples/live/design.json --out dist/carousels
```

Buka `dist/replay/edition.md` untuk membaca draft dan sumbernya. CI menjalankan replay dua kali dan membandingkan keluaran. Bundel publik menyimpan kandidat yang masuk ke prompt dan ketiga respons aktual agar dapat diperiksa ulang.

## Jalankan dengan sumber dan model terbaru

1. Tambahkan `GEMINI_API_KEY` sebagai [repository secret](https://github.com/ilhmnra/rumah123-weekly-ig/settings/secrets/actions).
2. Dari tab **Actions**, pilih **Weekly property editorial edition** lalu **Run workflow**. Gunakan pilihan Gemini 3.6 Flash jika 3.8 Flash sedang gagal melayani permintaan. Centang **Run the additional national-to-Jakarta negative review** untuk meminta model mengulang uji cakupan pada contoh yang dikomit.
3. Buka artefak **weekly-property-edition** pada run tersebut. PNG tiap post tersedia di `carousels/<event-id>/`. Jadwalnya setiap Senin pukul 07.17 WIB. Contoh pada repo juga dapat dibaca langsung saat signed out.

Untuk menjalankan dari terminal, set `GEMINI_API_KEY` di environment lalu gunakan perintah berikut. `GEMINI_MODEL` dapat dipakai untuk mengganti default `gemini-3.8-flash` sesuai akses proyek Google AI Studio.

```sh
python -m weekly_ig generate --out dist/live
python -m weekly_ig design --edition dist/live/edition.json --out dist/live/design.json
python -m weekly_ig render --edition dist/live/edition.json --design dist/live/design.json --out dist/live/carousels
python -m weekly_ig review-scope --edition examples/edition.json --out dist/live/scope-audit.json
```

## Temuan saat membangun

Indeks PKP memuat tanggal publikasi serta tanggal pelaporan di judul. Parser awal bisa mengambil 2 Desember dari judul rilis penyaluran KPP yang terbit 3 Desember. Parser sekarang membaca metadata kartu dan kasus ini punya uji regresi.

Run pertama berhenti saat kedua sumber timeout. Saya menambah satu percobaan ulang dengan waktu tunggu lebih panjang. Run berikutnya mengambil kedua sumber dan membuat dua draft, tetapi koneksi ke reviewer Gemini habis waktu. Saya memperpanjang waktu tunggu API, menurunkan tingkat reasoning pada model bawaan, dan membuat workflow melaporkan reviewer yang gagal sebagai `model_unavailable`. Draft tetap ditahan hingga ada keputusan review. [Run pertama](https://github.com/ilhmnra/rumah123-weekly-ig/actions/runs/47572127086) · [Run kedua](https://github.com/ilhmnra/rumah123-weekly-ig/actions/runs/47572307819)

Pada run selanjutnya, reviewer menyetujui angka penyaluran nasional, tetapi pemeriksaan manusia menemukan caption menyebutnya penyerapan anggaran dan menutup dengan pertanyaan tentang rumah subsidi. Rilis membedakan penyaluran KPP dan sosialisasi KPR FLPP. Saya memperjelas aturan untuk jenis dana, perbandingan antarperiode, dan nama program di kedua prompt. [Run sebelum perbaikan prompt](https://github.com/ilhmnra/rumah123-weekly-ig/actions/runs/47573100623) · [Rilis Kementerian PKP](https://pkp.go.id/berita/detail/hingga-2-desember-2026-realisasi-penyaluran-kredit-program-perumahan-secara-nasional-capai-rp-3205-triliun)

Pada contoh KPR, ringkasan RSS menyederhanakan dua kategori penghasilan menjadi Rp20–25 juta. Review otomatis lolos terhadap ringkasan tersebut. Pemeriksaan halaman lengkap menemukan bahwa nominalnya berlaku untuk kategori pemohon berbeda. Catatan editorial menahan draft itu untuk diperjelas. Perbaikan berikutnya adalah mengambil paragraf relevan dari halaman artikel sebelum mengekstrak fakta yang menyangkut syarat pengajuan. [Catatan editorial](examples/editorial-check.md)
