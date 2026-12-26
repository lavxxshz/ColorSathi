if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch((err) => console.warn('SW failed', err));
  });
}

// On logout, wipe cached pages first so the next person on this phone sees nothing of yours.
document.addEventListener('submit', async (event) => {
  const form = event.target;
  if (!form.matches || !form.matches('form[data-logout]')) return;
  event.preventDefault();
  try {
    const keys = await caches.keys();
    await Promise.all(keys.map((key) => caches.delete(key)));
  } catch (err) {
    console.warn('Cache clear failed', err);
  }
  form.submit();
});
