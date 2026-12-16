import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

const FRAME_SRC_RE = /^\/api\/videos\/[\w-]+\/frames\/[\w.-]+$/;

// Summaries are generated from third-party content, so only our own frame
// images may load; a remote image URL would fire a request on page open.
const components: Components = {
  img: ({ src, alt }) =>
    typeof src === "string" && FRAME_SRC_RE.test(src) ? (
      <img src={src} alt={alt ?? ""} loading="lazy" />
    ) : null,
  a: ({ href, children }) => (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ),
};

export default function SafeMarkdown({ children }: { children: string }) {
  return (
    <div className="summary-body markdown-body">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {children}
      </ReactMarkdown>
    </div>
  );
}
