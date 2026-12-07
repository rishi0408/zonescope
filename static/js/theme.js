// Runs before the page paints so the saved theme doesn't flash.
try { var t = localStorage.getItem('zs-theme'); if (t === 'light' || t === 'dark') document.documentElement.dataset.theme = t; } catch (e) {}
