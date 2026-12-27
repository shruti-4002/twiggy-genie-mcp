/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      colors: {
        twiggy: {
          50: "#FFF5F0",
          100: "#FFE6DB",
          200: "#FFC9B2",
          500: "#FF5A1F",
          600: "#EA580C",
          700: "#C2410C",
        },
      },
    },
  },
  plugins: [],
};
