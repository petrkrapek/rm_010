// Drobné vylepšení formuláře výsledku. Bez skriptu platí stejná pravidla na serveru.
for (const form of document.querySelectorAll(".result-form")) {
  const link = form.querySelector('[name="helpdesk_url"]');
  if (!link) continue;
  const sync = () => {
    const failed = form.querySelector('[name="result"][value="failed"]').checked;
    link.required = failed;
    link.disabled = !failed;
  };
  form.addEventListener("change", sync);
  sync();
}
