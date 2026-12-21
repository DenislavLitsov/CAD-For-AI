import type { Overlay, Pose } from "./api/client";

type Props = { report: Overlay; replay: (pose: Pose) => void };

function number(n: number) {
  return n.toLocaleString("en-US", { maximumSignificantDigits: 7 });
}
function names(pair: string[]) {
  return pair.map((part) => part.replace(/\/all$/, "")).join(" / ");
}

export function MotionReport({ report, replay }: Props) {
  const {
    first_contact_deg: angle,
    first_contact_mm: slide,
    first_contact_path_ratio: ratio,
    first_contact_pose: contact,
    first_overlap_pose: overlap,
    first_overlap_pair: overlapPair,
    first_overlap_path_ratio: overlapFraction,
    first_overlap_mm3: volume,
    review_interval: review,
    unresolved_intervals: uncertain,
  } = report;
  const steps = [];
  if (report.max_step_mm != null) steps.push(number(report.max_step_mm) + " mm");
  if (report.max_step_deg != null) steps.push(number(report.max_step_deg) + "°");
  return (
    <>
      {report.pair && <p>Closest parts · {names(report.pair)}</p>}
      {report.min_gap_mm != null && <p>Minimum gap · {number(report.min_gap_mm)} mm</p>}
      {report.max_overlap_mm3 != null && <p>Maximum overlap · {number(report.max_overlap_mm3)} mm³</p>}
      {report.poses != null && <p>{report.poses.toLocaleString()} poses checked</p>}
      {report.pose && Object.keys(report.pose).length > 0 && (
        <button className="primary" onClick={() => replay(report.pose)}>
          Show this pose
        </button>
      )}
      {angle != null && <p>First contact · {number(angle)}°</p>}
      {slide != null && <p>First contact · {number(slide)} mm</p>}
      {ratio != null && <p>First contact · {number(100 * ratio)}% of path</p>}
      {contact && (
        <>
          {report.first_contact_pair && <p>Contact pair · {names(report.first_contact_pair)}</p>}
          <button onClick={() => replay(contact)}>Show first contact</button>
        </>
      )}
      {overlap && overlapPair && overlapFraction != null && volume != null && volume > 0 && (
        <>
          <p>First sampled overlap · {names(overlapPair)}</p>
          <p>
            {number(volume)} mm³ at {number(100 * overlapFraction)}% of path
          </p>
          <button onClick={() => replay(overlap)}>Show first overlap</button>
        </>
      )}
      {report.min_gap_lower_mm != null && <p>Mesh gap lower bound · {number(report.min_gap_lower_mm)} mm</p>}
      {steps.length > 0 && <p>Largest joint step · {steps.join(" / ")}</p>}
      {report.max_relative_travel_mm != null && (
        <p>Maximum relative travel between samples · {number(report.max_relative_travel_mm)} mm</p>
      )}
      {uncertain != null && uncertain > 0 && (
        <div className="motion-interval">
          <strong>
            {uncertain.toLocaleString()} unresolved {uncertain === 1 ? "interval" : "intervals"}
          </strong>
          <p>
            {report.verdict === "incomplete" && "Clearance is unconfirmed. "}
            Contact or overlap can occur between samples. Check a narrower range or reduce the step.
          </p>
          {review && (
            <>
              <p>
                Review {names(review.pair)} · up to {number(review.travel_mm)} mm of relative travel.
              </p>
              <button onClick={() => replay(review.from_pose)}>Show interval start</button>
              <button onClick={() => replay(review.to_pose)}>Show interval end</button>
            </>
          )}
        </div>
      )}
    </>
  );
}
