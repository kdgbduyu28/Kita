/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{ts,tsx}"],
  theme: {
    extend: {
      colors: {
        kita: { 50: "#f0fdf6", 100: "#dcfcea", 500: "#16a35a", 600: "#0e8447", 700: "#0e6e3e", 900: "#0b3d24" },
      },
    },
  },
  plugins: [],
};
