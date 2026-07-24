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
    caption.textContent = input.files.length > 1
      ? `已选择 ${input.files.length} 张图片`
      : input.files.length
        ? input.files[0].name
        : input.dataset.emptyCaption;
  });
});

document.querySelectorAll(".workspace-home form[method='post']").forEach((form) => {
  form.addEventListener("submit", () => {
    try {
      sessionStorage.setItem("ouzhiReturnToWorkspace", "1");
    } catch (_) {}
  });
});

const workspaceQuery = new URLSearchParams(window.location.search).get("q")?.trim().toLocaleLowerCase();
if (workspaceQuery && document.querySelector(".workspace-home")) {
  document.querySelectorAll(".product-card").forEach((card) => {
    card.hidden = !card.textContent.toLocaleLowerCase().includes(workspaceQuery);
  });
}

const selectionForm = document.querySelector("[data-quick-batch-selection]");
if (selectionForm) {
  const boxes = [...selectionForm.querySelectorAll('input[name="product_ids"]:not(:disabled)')];
  const count = selectionForm.querySelector("[data-selection-count]");
  const total = selectionForm.querySelector("[data-selection-total]");
  const submit = selectionForm.querySelector('[type="submit"]');
  const perItem = Number(selectionForm.dataset.estimatedCostPerItem);
  const refresh = () => {
    const selected = boxes.filter((box) => box.checked).length;
    count.textContent = String(selected);
    total.textContent = (selected * perItem).toFixed(2);
    submit.disabled = selected === 0;
    boxes.forEach((box) => {
      box.closest("[data-selectable-product]")?.classList.toggle("is-selected", box.checked);
    });
  };
  boxes.forEach((box) => box.addEventListener("change", refresh));
  refresh();
}

document.querySelectorAll("[data-product-picker]").forEach((picker) => {
  const select = picker.querySelector("[data-product-picker-select]");
  const trigger = picker.querySelector("[data-product-picker-trigger]");
  const panel = picker.querySelector("[data-product-picker-panel]");
  const search = picker.querySelector("[data-product-picker-search]");
  const empty = picker.querySelector("[data-product-picker-empty]");
  const name = picker.querySelector("[data-product-picker-name]");
  const meta = picker.querySelector("[data-product-picker-meta]");
  const selectedImage = picker.querySelector("[data-product-picker-image]");
  const options = [...picker.querySelectorAll("[data-product-picker-option]")];

  if (!select || !trigger || !panel || !search || !options.length) return;

  const close = () => {
    panel.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
  };

  const open = () => {
    panel.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    search.focus();
  };

  const sync = (value) => {
    const option = options.find((item) => item.dataset.value === value) || options[0];
    select.value = option.dataset.value;
    name.textContent = option.dataset.name;
    meta.textContent = option.dataset.meta;
    options.forEach((item) => item.setAttribute("aria-selected", String(item === option)));

    const image = option.querySelector("img");
    if (image?.src) {
      selectedImage.src = image.src;
      selectedImage.hidden = false;
    }
  };

  trigger.addEventListener("click", () => panel.hidden ? open() : close());
  trigger.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      open();
    }
  });

  search.addEventListener("input", () => {
    const query = search.value.trim().toLocaleLowerCase();
    let visible = 0;
    options.forEach((option) => {
      option.hidden = !option.dataset.search.toLocaleLowerCase().includes(query);
      if (!option.hidden) visible += 1;
    });
    empty.hidden = visible !== 0;
  });

  options.forEach((option) => {
    option.addEventListener("click", () => {
      sync(option.dataset.value);
      select.dispatchEvent(new Event("change", { bubbles: true }));
      search.value = "";
      options.forEach((item) => { item.hidden = false; });
      empty.hidden = true;
      close();
      trigger.focus();
    });
    option.querySelector("img")?.addEventListener("error", (event) => {
      event.currentTarget.hidden = true;
    });
  });

  selectedImage.addEventListener("error", () => { selectedImage.hidden = true; });
  document.addEventListener("click", (event) => {
    if (!picker.contains(event.target)) close();
  });
  picker.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      close();
      trigger.focus();
    }
  });

  sync(select.value);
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

const navToggle = document.querySelector("[data-nav-toggle]");
const navMenu = document.querySelector("[data-nav-menu]");

if (navToggle && navMenu) {
  const closeMenu = () => {
    navMenu.classList.remove("is-open");
    navToggle.setAttribute("aria-expanded", "false");
  };

  navToggle.addEventListener("click", () => {
    const isOpen = navMenu.classList.toggle("is-open");
    navToggle.setAttribute("aria-expanded", String(isOpen));
  });

  navMenu.querySelectorAll("a").forEach((link) => link.addEventListener("click", closeMenu));
  document.addEventListener("click", (event) => {
    if (!event.target.closest("[data-site-nav]")) closeMenu();
  });
}

const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

if (!reducedMotion.matches) {
  document.querySelectorAll("[data-parallax-stage]").forEach((stage) => {
    const layers = stage.querySelectorAll("[data-parallax-layer]");
    let frame = 0;

    stage.addEventListener("pointermove", (event) => {
      if (event.pointerType === "touch") return;
      const bounds = stage.getBoundingClientRect();
      const x = event.clientX - (bounds.left + bounds.width / 2);
      const y = event.clientY - (bounds.top + bounds.height / 2);

      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        layers.forEach((layer) => {
          const depth = Number(layer.dataset.depth || 0.03);
          layer.style.setProperty("--parallax-x", `${(x * depth).toFixed(2)}px`);
          layer.style.setProperty("--parallax-y", `${(y * depth).toFixed(2)}px`);
        });
      });
    });

    stage.addEventListener("pointerleave", () => {
      layers.forEach((layer) => {
        layer.style.setProperty("--parallax-x", "0px");
        layer.style.setProperty("--parallax-y", "0px");
      });
    });
  });

  document.querySelectorAll("[data-magnetic]").forEach((target) => {
    target.addEventListener("pointermove", (event) => {
      if (event.pointerType === "touch") return;
      const bounds = target.getBoundingClientRect();
      target.style.setProperty("--magnetic-x", `${(event.clientX - bounds.left - bounds.width / 2) * 0.08}px`);
      target.style.setProperty("--magnetic-y", `${(event.clientY - bounds.top - bounds.height / 2) * 0.12}px`);
    });
    target.addEventListener("pointerleave", () => {
      target.style.setProperty("--magnetic-x", "0px");
      target.style.setProperty("--magnetic-y", "0px");
    });
  });
}

document.querySelectorAll("[data-quick-confirm]").forEach((form) => {
  const defaultInput = form.querySelector("[data-quick-default-count]");
  const overrides = [...form.querySelectorAll("[data-quick-variant-count]")];
  const totalTargets = form.querySelectorAll("[data-quick-video-total], [data-quick-submit-total]");
  const costTarget = form.querySelector("[data-quick-total-cost]");
  const budgetInput = form.querySelector('input[name="budget_limit"]');
  const unitCost = Number(form.dataset.costPerItem || 0);

  const recalculate = () => {
    const fallback = Math.min(10, Math.max(1, Number(defaultInput?.value || 1)));
    const total = overrides.reduce((sum, input) => {
      const raw = input.value.trim();
      const count = raw ? Math.min(10, Math.max(1, Number(raw))) : fallback;
      return sum + (Number.isFinite(count) ? count : fallback);
    }, 0);
    const cost = (total * unitCost).toFixed(2);
    totalTargets.forEach((target) => { target.textContent = String(total); });
    if (costTarget) costTarget.textContent = cost;
    if (budgetInput) {
      budgetInput.min = cost;
      budgetInput.value = cost;
    }
  };

  defaultInput?.addEventListener("input", recalculate);
  overrides.forEach((input) => input.addEventListener("input", recalculate));
});

document.querySelectorAll("[data-folder-unit]").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll("[data-folder-unit-select]").forEach((select) => {
      select.value = button.dataset.folderUnit;
    });
  });
});

document.querySelector("[data-folder-clear-dimensions]")?.addEventListener("click", () => {
  document.querySelectorAll('.folder-preview-table input[type="number"]').forEach((input) => {
    input.value = "";
  });
});

document.querySelector("[data-folder-profile]")?.addEventListener("change", (event) => {
  document.querySelectorAll("[data-folder-profile-select]").forEach((select) => {
    select.value = event.target.value;
    select.dispatchEvent(new Event("change", { bubbles: true }));
  });
});

const dimensionProfiles = {
  standard: { title: "标准长宽高", labels: ["长", "宽", "高"] },
  round: { title: "圆形产品", labels: ["直径", "高度"] },
  long_tool: { title: "长柄工具", labels: ["总长", "最大宽度", "最大厚度"] },
  flat: { title: "扁平产品", labels: ["长", "宽", "厚度"] },
  bag: { title: "包袋", labels: ["宽", "高", "厚度"] },
  apparel: { title: "服装", labels: ["衣长", "胸宽", "袖长"] },
  cable: { title: "线材", labels: ["总长", "线径"] },
  custom: { title: "自定义尺寸", labels: ["尺寸1", "尺寸2", "尺寸3"] },
};

document.querySelectorAll("[data-dimension-profile]").forEach((container) => {
  const select = container.querySelector("[data-dimension-profile-select]");
  const slots = [...container.querySelectorAll("[data-dimension-slot]")];
  const summary = container.querySelector("[data-dimension-summary]");
  const unit = container.querySelector('select[name$="dimension_unit"]');

  const refresh = () => {
    const profile = dimensionProfiles[select?.value] || dimensionProfiles.standard;
    const isCustom = select?.value === "custom";
    slots.forEach((slot, index) => {
      const customLabel = slot.querySelector("[data-custom-dimension-label]");
      const value = slot.querySelector("[data-dimension-value]");
      const hidden = index >= profile.labels.length;
      slot.hidden = hidden;
      if (value) value.required = !hidden;
      if (customLabel) {
        customLabel.hidden = !isCustom;
        customLabel.required = isCustom && !hidden;
      }
      const label = isCustom ? customLabel?.value.trim() : profile.labels[index];
      const target = slot.querySelector("[data-dimension-label]");
      if (target) target.textContent = label || `尺寸${index + 1}`;
    });
    const parts = slots
      .filter((slot) => !slot.hidden)
      .map((slot, index) => {
        const customLabel = slot.querySelector("[data-custom-dimension-label]");
        const label = isCustom ? customLabel?.value.trim() : profile.labels[index];
        const value = slot.querySelector("[data-dimension-value]")?.value.trim();
        return label && value ? `${label} ${value} ${unit?.value || "cm"}` : "";
      })
      .filter(Boolean);
    if (summary) {
      summary.textContent = parts.length
        ? `${profile.title}：${parts.join("，")}`
        : "填写尺寸后，AI 会按真实比例设计人物手持和场景构图。";
    }
  };

  select?.addEventListener("change", refresh);
  container.querySelectorAll("input, select").forEach((input) => {
    input.addEventListener("input", refresh);
    input.addEventListener("change", refresh);
  });
  refresh();
});

const handbookDialog = document.querySelector("#user-handbook-dialog");
const closeHandbook = () => {
  if (handbookDialog?.open) handbookDialog.close();
};

document.querySelectorAll("[data-handbook-open]").forEach((button) => {
  button.addEventListener("click", () => {
    if (!handbookDialog) return;
    if (typeof handbookDialog.showModal === "function") handbookDialog.showModal();
    else handbookDialog.setAttribute("open", "");
  });
});

document.querySelectorAll("[data-handbook-close]").forEach((button) => {
  button.addEventListener("click", closeHandbook);
});

handbookDialog?.addEventListener("click", (event) => {
  if (event.target === handbookDialog) closeHandbook();
});

const runSelectAll = document.querySelector("[data-run-select-all]");
const runSelections = [...document.querySelectorAll("[data-run-select]")];
const refreshRunSelectAll = () => {
  if (!runSelectAll) return;
  const checked = runSelections.filter((input) => input.checked).length;
  runSelectAll.checked = runSelections.length > 0 && checked === runSelections.length;
  runSelectAll.indeterminate = checked > 0 && checked < runSelections.length;
};
runSelectAll?.addEventListener("change", () => {
  runSelections.forEach((input) => { input.checked = runSelectAll.checked; });
  refreshRunSelectAll();
});
runSelections.forEach((input) => input.addEventListener("change", refreshRunSelectAll));
