// Classic script in <head>: applies the saved text style before the first paint.
(() => {
  for (const [attribute, key] of [['font', 'careerlens-font'], ['textSize', 'careerlens-text-size']]) {
    try { const value = localStorage.getItem(key); if (value) document.documentElement.dataset[attribute] = value; } catch { /* Storage is optional. */ }
  }
})();
