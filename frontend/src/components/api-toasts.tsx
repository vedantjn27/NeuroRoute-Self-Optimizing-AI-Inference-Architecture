import { useEffect, useState } from "react";
import { X } from "lucide-react";

type Notice = { id: number; message: string; code: string; traceId: string | null };
let sequence = 0;

export function ApiToasts() {
  const [notices, setNotices] = useState<Notice[]>([]);
  useEffect(() => {
    const receive = (event: Event) => {
      const detail = (event as CustomEvent<Omit<Notice, "id">>).detail;
      const notice = { ...detail, id: ++sequence };
      setNotices((current) => current.some((item) => item.code === notice.code && item.message === notice.message) ? current : [...current.slice(-2), notice]);
      window.setTimeout(() => setNotices((current) => current.filter((item) => item.id !== notice.id)), 8000);
    };
    window.addEventListener("neuroroute:api-error", receive);
    return () => window.removeEventListener("neuroroute:api-error", receive);
  }, []);
  return <div className="api-toast-stack" aria-live="assertive">{notices.map((notice) => <div className="api-toast" role="alert" key={notice.id}><div><strong>Request failed</strong><p>{notice.message}</p></div><button type="button" aria-label="Dismiss error" onClick={() => setNotices((current) => current.filter((item) => item.id !== notice.id))}><X size={16} /></button></div>)}</div>;
}
