// The top of a page: its name, one line on what it is for, and what can be done here.
export default function PageHead({ title, said, way, children }: { title: React.ReactNode; said?: React.ReactNode; way?: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="page-head">
      <div className="said">{way && <div className="crumb-line">{way}</div>}<h1>{title}</h1>{said && <p>{said}</p>}</div>
      {children}
    </div>
  );
}

/** The one line of a list that has nothing in it: what belongs here, and the button that begins it. */
export function EmptyRow({ span, title, children, action }: { span: number; title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return <tr><td colSpan={span} className="empty-cell"><div className="empty"><b>{title}</b>{children && <span>{children}</span>}{action}</div></td></tr>;
}
