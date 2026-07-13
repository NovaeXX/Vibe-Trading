import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";


interface ReportBodyProps {
  markdown: string;
  compact?: boolean;
}


export function ReportBody({ markdown, compact = false }: ReportBodyProps) {
  return (
    <article className="report-markdown" data-compact={compact || undefined}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ children, ...props }) => (
            <a {...props} target="_blank" rel="noreferrer">
              {children}
            </a>
          ),
        }}
      >
        {markdown}
      </ReactMarkdown>
    </article>
  );
}
