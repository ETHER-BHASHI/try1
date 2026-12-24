/* Simple, reliable autocomplete for text inputs -- substring match, case-insensitive,
   works the same in every browser (unlike native <datalist>, which filters
   inconsistently between Chrome/Firefox/Edge). Fully offline, no dependencies.

   Usage: attachAutocomplete('input-id', ['Option A', 'Option B', ...])
*/
function attachAutocomplete(inputId, options) {
  const input = document.getElementById(inputId);
  if (!input) return;

  // Wrap the input in its own small positioning container, regardless of
  // whatever HTML surrounds it (a form with no wrapping <div>, a grid cell,
  // etc.) -- this guarantees the suggestions box sits directly under THIS
  // input, not 100% down whatever larger container it happens to be inside.
  const wrapper = document.createElement('div');
  wrapper.style.position = 'relative';
  input.parentNode.insertBefore(wrapper, input);
  wrapper.appendChild(input);

  const box = document.createElement('div');
  box.className = 'autocomplete-box';
  box.style.display = 'none';
  wrapper.appendChild(box);
  input.setAttribute('autocomplete', 'off');

  let activeIndex = -1;

  function render(matches) {
    box.innerHTML = '';
    if (matches.length === 0) { box.style.display = 'none'; return; }
    matches.slice(0, 25).forEach((opt, i) => {
      const item = document.createElement('div');
      item.className = 'autocomplete-item';
      item.textContent = opt;
      item.addEventListener('mousedown', (e) => {
        e.preventDefault();
        input.value = opt;
        box.style.display = 'none';
      });
      box.appendChild(item);
    });
    box.style.display = 'block';
    activeIndex = -1;
  }

  function filterAndShow() {
    const q = input.value.trim().toLowerCase();
    if (!q) {
      // Nothing typed yet -- show the full list (like clicking a normal dropdown),
      // instead of hiding until the user starts typing.
      render(options);
      return;
    }
    const matches = options.filter(o => o.toLowerCase().includes(q));
    render(matches);
  }

  input.addEventListener('input', filterAndShow);
  input.addEventListener('focus', filterAndShow);

  input.addEventListener('keydown', (e) => {
    const items = box.querySelectorAll('.autocomplete-item');
    if (!items.length) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      activeIndex = Math.min(activeIndex + 1, items.length - 1);
      items.forEach((it, i) => it.classList.toggle('active', i === activeIndex));
      items[activeIndex].scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      activeIndex = Math.max(activeIndex - 1, 0);
      items.forEach((it, i) => it.classList.toggle('active', i === activeIndex));
      items[activeIndex].scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'Enter') {
      if (activeIndex >= 0) {
        e.preventDefault();
        input.value = items[activeIndex].textContent;
        box.style.display = 'none';
      }
    } else if (e.key === 'Escape') {
      box.style.display = 'none';
    }
  });

  document.addEventListener('click', (e) => {
    if (e.target !== input) box.style.display = 'none';
  });
}
