/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{js,jsx}'],
  theme: {
    extend: {
      colors: {
        brand: {
          orange: '#FC8019',
          deep: '#E85D04',
          cream: '#FFF8F2',
          text: '#222222',
          muted: '#6B7280',
          success: '#16A34A',
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', '-apple-system', 'Segoe UI', 'Roboto', 'sans-serif'],
        display: ['Plus Jakarta Sans', 'Inter', 'system-ui', 'sans-serif'],
      },
      boxShadow: {
        card: '0 4px 20px -2px rgba(34, 34, 34, 0.06), 0 2px 8px -2px rgba(34, 34, 34, 0.04)',
        elevated: '0 10px 30px -5px rgba(252, 128, 25, 0.14), 0 4px 12px -2px rgba(34, 34, 34, 0.05)',
      },
    },
  },
  plugins: [],
};
