document.querySelectorAll(".file-input").forEach((input) => {
  input.addEventListener("change", () => {
    const caption = input.closest(".upload-zone")?.querySelector(".file-caption");
    if (!caption) return;
    caption.textContent = input.files.length
      ? `已选择 ${input.files.length} 张图片`
      : "支持多图，单张不超过 30 MB";
  });
});

document.querySelectorAll("[data-confirm-paid]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (!window.confirm(form.dataset.confirmPaid)) event.preventDefault();
  });
});
