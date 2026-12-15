import { useEffect, useState } from "react";
import { bytes, type Transfer } from "./api/transfer";
import "./Progress.css";

/** Keep elapsed updates local to the label. Screen readers hear phase changes only. */
export function Progress({
  title,
  transfer,
  phase,
  started,
}: {
  title: string;
  transfer?: Transfer;
  phase?: string;
  started?: number;
}) {
  const [begin] = useState(() => performance.now());
  const [now, setNow] = useState(begin);
  useEffect(() => {
    const timer = setInterval(() => setNow(performance.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  const elapsed = Math.max(0, Math.floor((now - (started ?? begin)) / 1000));
  const size = transfer?.total;
  const received = transfer?.received ?? 0;
  return (
    <div className="job-progress">
      <div role="status">
        <span>{title}</span>
        {phase && <small>{phase}</small>}
      </div>
      <div className="job-meter">
        <progress aria-label={phase ?? title} value={size ? received : undefined} max={size ?? 1} />
        {transfer && (
          <span>
            {bytes(received)}
            {size ? " / " + bytes(size) : ""}
          </span>
        )}
        <span aria-label="Elapsed time">{elapsed}s</span>
      </div>
    </div>
  );
}
