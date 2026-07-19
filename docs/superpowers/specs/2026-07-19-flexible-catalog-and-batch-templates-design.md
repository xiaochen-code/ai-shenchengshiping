# Flexible Catalog and Batch Template Design

**Date:** 2026-07-19

## Goal

Make the product catalog easy to import when the user only has a product name,
SKU, and product images, while preserving the existing detailed catalog format.
Also provide a downloadable standard XLSX template for batch video briefs.

## Product Catalog Input Contract

The catalog importer accepts CSV and XLSX files whose headers are any subset of
the existing known catalog headers, in any order.

- Required headers: `SKU`, `产品名称`.
- Optional headers: `系列`, `品牌`, `型号`, `颜色`, `规格JSON`,
  `系列共用卖点`, `系列禁用声明`, `别名`, `图片`, `产品备注`.
- `系列` defaults to `产品名称` when absent or blank.
- `规格JSON` defaults to `{}` when absent or blank.
- All other absent optional values default to their existing empty values.
- Unknown, blank, or duplicate headers are rejected with a clear message so
  misspelled field names do not silently lose data.
- Existing full-header files continue to import without behavior changes.

The importer continues to validate every row independently. `SKU` and
`产品名称` must contain non-empty valid values. A bad row is reported without
preventing valid sibling rows from importing.

## Product Images

Excel-embedded images are out of scope. The `图片` cell accepts the existing
pipe-separated references:

- A filename such as `HD-PINK-01__01.png`, resolved from the separately uploaded
  image ZIP.
- A public HTTPS image URL, fetched through the existing SSRF-safe downloader.

ZIP filenames continue to follow `<SKU>.<ext>` or `<SKU>__<order>.<ext>` and
support PNG, JPEG, and WebP. If a row references an unavailable image, the
product may still import with `missing_images`, but it cannot be selected for
batch video generation until at least one valid image is attached.

## Product Templates

The product import page exposes two downloads:

1. **简版模板** — active sheet contains only `SKU`, `产品名称`, and `图片`, plus
   one sample row using a ZIP filename.
2. **完整模板** — preserves the current 12-column template for advanced product
   metadata.

The simple template is the primary action. Both workbooks keep the importable
data on the active first sheet and place concise guidance on a separate `说明`
sheet. The guidance distinguishes required fields from optional fields and
explains that image filenames require a separately uploaded ZIP.

## Batch Video Template

The batch upload page adds a `下载 XLSX 模板` action. The generated workbook uses
the current standard brief headers in their accepted order:

`任务编号 | SKU | 产品名称 | 品牌 | 型号 | 颜色 | 规格JSON | 场景 | 钩子 | 卖点 | 镜头或对白要求 | 图片 | 备注`

The sample row demonstrates a SKU-led request with optional creative fields.
`SKU` is the recommended matching key; the remaining identity and creative
fields may be blank. A blank `规格JSON` is treated as `{}`. The template does
not itself create or start paid video runs. Its separate `说明` sheet documents
which fields are used for matching and which fields shape the creative request;
the active first sheet remains directly uploadable.

## Web Routes and UI

- Keep `/products/import/template.xlsx` as the full template route for backward
  compatibility.
- Add `/products/import/simple-template.xlsx` for the minimal product catalog.
- Add `/batches/template.xlsx` for the standard batch-video workbook.
- Add clear download buttons and image-ZIP guidance to the existing import
  pages without changing upload endpoints.

All template responses use the XLSX media type and an attachment filename.

## Error Handling

- Reject catalog files missing `SKU` or `产品名称` before processing rows.
- Reject unknown, blank, and duplicate headers before processing rows.
- Preserve row-level JSON and field validation messages.
- Keep missing-image reporting non-fatal and show that video generation remains
  unavailable until an image exists.
- Batch template generation is local and deterministic and never calls model
  providers.

## Testing

Tests must prove:

- A three-column `SKU`/`产品名称`/`图片` CSV and XLSX parse successfully.
- Missing `系列` becomes the product name and blank or absent `规格JSON` becomes
  an empty dictionary.
- Existing full templates remain accepted.
- Missing required, unknown, blank, and duplicate headers are rejected.
- Both product templates contain the intended headers and guidance.
- The batch workbook contains the exact standard headers and a parseable sample
  row.
- Product and batch template download routes render on their respective pages.
- Existing catalog import, batch parsing, Web, Ruff, and full offline tests stay
  green.

No paid-provider smoke test is needed because this change only affects local
file parsing and deterministic workbook generation.
