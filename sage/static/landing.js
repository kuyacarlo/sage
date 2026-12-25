(function () {
  const button = document.getElementById("copy-sample-prompt");
  const prompt = document.getElementById("sample-prompt-text");
  if (!button || !prompt) return;
  const label = button.querySelector("span");
  button.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(prompt.textContent.trim());
      if (label) {
        const original = label.textContent;
        label.textContent = "Copied";
        setTimeout(() => {
          label.textContent = original;
        }, 1600);
      }
    } catch (error) {
      if (label) label.textContent = "Press Ctrl+C";
    }
  });
})();
