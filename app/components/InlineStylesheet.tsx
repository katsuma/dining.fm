import css from "@/app.css?inline";

const STYLE_ID = "app-css";

/**
 * The browser build reads the CSS back from the server-rendered document, so
 * that it is not downloaded a second time as part of the JavaScript. In
 * development the imported CSS is used directly to keep hot reloading working.
 */
const inlineCss =
  import.meta.env.SSR || import.meta.env.DEV
    ? css
    : (document.getElementById(STYLE_ID)?.textContent ?? "");

/**
 * The site's CSS, embedded in the HTML so that the first render does not wait
 * for another request.
 */
export const InlineStylesheet = () => (
  <style id={STYLE_ID} dangerouslySetInnerHTML={{ __html: inlineCss }} />
);
