const storageKey = 'cemas-theme'

export function initializeTheme() {
  try {
    document.documentElement.dataset.theme = localStorage.getItem(storageKey) === 'dark' ? 'dark' : 'light'
  } catch {
    document.documentElement.dataset.theme = 'light'
  }
}

export function setTheme(theme) {
  document.documentElement.dataset.theme = theme
  try {
    localStorage.setItem(storageKey, theme)
  } catch {
    // The current tab can still change themes if storage is unavailable.
  }
}
