document.querySelectorAll(".file-input").forEach((input) => {
  input.addEventListener("change", () => {
    const caption = input.closest(".upload-zone")?.querySelector(".file-caption");
    if (!caption) return;
    caption.textContent = input.files.length
      ? `已选择 ${input.files.length} 张图片`
      : "支持多图，单张不超过 30 MB";
  });
});

document.querySelectorAll("[data-file-caption]").forEach((input) => {
  input.addEventListener("change", () => {
    const caption = document.getElementById(input.dataset.fileCaption);
    if (!caption) return;
    caption.textContent = input.files.length
      ? input.files[0].name
      : input.dataset.emptyCaption;
  });
});

document.querySelectorAll("form[data-submit-label]").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (form.dataset.submitting === "true") {
      event.preventDefault();
      return;
    }

    form.dataset.submitting = "true";
    form.setAttribute("aria-busy", "true");

    form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach((button) => {
      button.disabled = true;
      if (button.tagName === "BUTTON") {
        button.replaceChildren();
        const spinner = document.createElement("span");
        spinner.className = "spinner";
        spinner.setAttribute("aria-hidden", "true");
        button.append(spinner, document.createTextNode(form.dataset.submitLabel));
      } else {
        button.value = form.dataset.submitLabel;
      }
    });

    const feedback = form.querySelector("[data-submit-status]");
    if (feedback) {
      feedback.hidden = false;
      feedback.textContent = form.dataset.submitMessage || form.dataset.submitLabel;
    }

    const statusTarget = document.getElementById(form.dataset.statusTarget || "");
    if (statusTarget) {
      statusTarget.classList.forEach((className) => {
        if (className !== "status-badge" && className.startsWith("status-")) {
          statusTarget.classList.remove(className);
        }
      });
      statusTarget.classList.add("status-running");
      statusTarget.textContent = form.dataset.runningStatus || form.dataset.submitLabel;
    }
  });
});
