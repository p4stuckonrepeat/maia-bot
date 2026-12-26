const name = 'hiraku.private.move-key.v1';
const field = document.getElementById('key');
const forget = document.getElementById('forget');
function render(saved) {
  document.getElementById('status').textContent = saved ? 'Key saved in this browser' : 'A Move Key is required';
  forget.hidden = !saved;
  field.value = '';
}
chrome.storage.local.get(name).then(data => render(Boolean(data[name])));
document.getElementById('keyform').onsubmit = async event => {
  event.preventDefault();
  const key = field.value.trim();
  if (!key) return;
  await chrome.storage.local.set({[name]: key});
  render(true);
};
forget.onclick = async () => {
  await chrome.storage.local.remove(name);
  render(false);
};
