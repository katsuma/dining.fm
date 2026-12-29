/**
 * Loads stylesheets without blocking the first render. `media="print"` makes
 * the browser fetch them at low priority; they apply once loaded. Without
 * JavaScript they are loaded as regular stylesheets.
 *
 * Render this before any blocking stylesheet: an inline script waits for the
 * stylesheets that precede it.
 */
export const NonBlockingStylesheets = ({ hrefs }: { hrefs: string[] }) => (
  <>
    <script
      dangerouslySetInnerHTML={{
        __html: `${JSON.stringify(hrefs)}.forEach(function(href){var link=document.createElement("link");link.rel="stylesheet";link.media="print";link.onload=function(){link.media="all"};link.href=href;document.head.appendChild(link)})`,
      }}
    />
    <noscript>
      {hrefs.map((href) => (
        <link key={href} rel="stylesheet" href={href} />
      ))}
    </noscript>
  </>
);
