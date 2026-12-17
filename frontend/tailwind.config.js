/**
 * Tailwind for Trip Budget Monitor.
 *
 * Two deliberate choices keep every existing page looking EXACTLY as before:
 *   1. prefix: 'tw-'      -> utilities are written `tw-flex`, `tw-bg-canvas` ... so they can
 *                            never collide with the existing hand-written classes
 *                            (.card, .hidden, .grid, .container ...).
 *   2. preflight: false   -> Tailwind's global CSS reset is NOT applied; the pages already
 *                            ship their own reset and rely on it.
 *
 * The built file (static/css/tailwind.css) is committed, so deploying needs no Node.
 * Rebuild after editing templates:   cd frontend && npm run build:css
 */
const path = require('path');
const root = (p) => path.join(__dirname, '..', p);

module.exports = {
  prefix: 'tw-',
  corePlugins: { preflight: false },
  content: [
    root('templates/**/*.html'),
    root('trip/templates/**/*.html'),
    root('accounts/templates/**/*.html'),
    root('notifications/templates/**/*.html'),
    root('static/*.js'),
  ],
  // Dark mode follows the app's own switch: <html data-theme="dark">
  darkMode: ['selector', '[data-theme="dark"]'],
  theme: {
    extend: {
      // Colors read the CSS variables each page already defines, so `tw-bg-panel`
      // flips to the dark palette automatically. The 2nd value is the fallback.
      colors: {
        canvas:   'var(--bg, #f0f4f8)',
        panel:    'var(--white, #ffffff)',
        surface:  'var(--surface, #f8f9ff)',
        line:     'var(--border, #e5e7eb)',
        brand:    'var(--accent, #6366f1)',
        'brand-lt': 'var(--accent-lt, #eef2ff)',
        'brand-md': 'var(--accent-md, #c7d2fe)',
        ink:      'var(--text, #1f2937)',
        'ink-md': 'var(--text-md, #374151)',
        muted:    'var(--muted, #6b7280)',
        ok:       'var(--green, #10b981)',
        danger:   'var(--red, #ef4444)',
        warn:     'var(--yellow, #f59e0b)',
      },
      fontFamily: {
        app: ['-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'sans-serif'],
      },
      keyframes: {
        'grad-move':  { '0%,100%': { backgroundPosition: '0% center' }, '50%': { backgroundPosition: '100% center' } },
        wobble:       { '0%,100%': { transform: 'rotate(-15deg)' }, '50%': { transform: 'rotate(15deg)' } },
        'dot-grid':   { '0%,100%': { opacity: '.35', transform: 'scale(1)' }, '50%': { opacity: '1', transform: 'scale(1.5)', background: '#6366f1' } },
        'dot-bounce': { '0%,80%,100%': { transform: 'scale(1)', opacity: '.3' }, '40%': { transform: 'scale(1.5)', opacity: '1' } },
        'dot-pulse':  { '0%,100%': { transform: 'scale(1)', opacity: '1' }, '50%': { transform: 'scale(1.4)', opacity: '.6' } },
        'pulse-ring': { '0%': { boxShadow: '0 0 0 0 rgba(99,102,241,.35)' }, '70%': { boxShadow: '0 0 0 18px rgba(99,102,241,0)' }, '100%': { boxShadow: '0 0 0 0 rgba(99,102,241,0)' } },
        shake:        { '0%,100%': { transform: 'rotate(0)' }, '15%': { transform: 'rotate(-12deg)' }, '30%': { transform: 'rotate(12deg)' }, '45%': { transform: 'rotate(-8deg)' }, '60%': { transform: 'rotate(8deg)' }, '75%': { transform: 'rotate(0)' } },
        'bar-blink':  { '0%,100%': { opacity: '.25', background: '#d1d5db' }, '50%': { opacity: '1', background: '#6366f1' } },
        'fade-up':    { from: { opacity: '0', transform: 'translateY(10px)' }, to: { opacity: '1', transform: 'translateY(0)' } },
        'fill-bar':   { '0%': { width: '0%' }, '20%': { width: '55%' }, '50%': { width: '78%' }, '80%': { width: '90%' }, '100%': { width: '95%' } },
      },
      animation: {
        'grad-move':  'grad-move 4s ease infinite',
        wobble:       'wobble 3s ease-in-out infinite',
        'dot-grid':   'dot-grid 2s ease-in-out infinite',
        'dot-bounce': 'dot-bounce 1.2s ease-in-out infinite',
        'dot-pulse':  'dot-pulse 1s ease-in-out infinite',
        'pulse-ring': 'pulse-ring 2.5s ease-out infinite',
        shake:        'shake 3s ease-in-out infinite',
        'bar-blink':  'bar-blink 1.6s ease-in-out infinite',
        'fade-up':    'fade-up .5s ease both',
        'fill-bar':   'fill-bar 1.8s cubic-bezier(.4,0,.2,1) forwards',
      },
    },
  },
  plugins: [],
};
