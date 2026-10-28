/** The MCR mark: the M in the signal violet, C and R in the same stroke, and
 *  a lit dot where the line would print next, the same dot that ends the
 *  fleet curve on Home. */
export default function McrMark() {
  return (
    <svg className="mcr-mark" viewBox="0 0 60 20" role="img" aria-label="MCR">
      <defs>
        <linearGradient id="mcr-m" x1="0" y1="1" x2="1" y2="0">
          <stop offset="0" stopColor="var(--signal)" stopOpacity=".55" />
          <stop offset="1" stopColor="var(--signal-strong)" />
        </linearGradient>
      </defs>
      <path className="m" d="M2 18 V4 L9.5 13 L17 4 V18" stroke="url(#mcr-m)" />
      <path d="M34 6.2 A7.3 7.3 0 1 0 34 15.8" />
      <path d="M40.5 18 V4 H46.5 A4.4 4.4 0 0 1 46.5 12.8 H40.5 M45.8 12.8 L51.5 18" />
      <circle className="tick" cx="56.5" cy="4" r="1.9" />
    </svg>
  );
}
