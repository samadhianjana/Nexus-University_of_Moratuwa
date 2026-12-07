// Small line-icon set (24x24 grid, 1.75 stroke). Decorative by default: pass `label` when an icon carries meaning.
const PATHS = {
  plane: "M10.5 21 12 18l1.5 3M12 18V14m0 0-9 3v-2l9-6V4.5a1.5 1.5 0 0 1 3 0V9l6 4v2l-6-2v5",
  radar: "M12 12 19 5M21 12a9 9 0 1 1-9-9m5 9a5 5 0 1 1-5-5m1 5a1 1 0 1 1-2 0 1 1 0 0 1 2 0",
  shield: "M12 3 4.5 6v5.5c0 4.6 3.2 8.4 7.5 9.5 4.3-1.1 7.5-4.9 7.5-9.5V6L12 3Zm-3 9 2 2 4-4",
  clock: "M12 7v5l3 2m6-2a9 9 0 1 1-18 0 9 9 0 0 1 18 0",
  chart: "M4 20V10m6 10V4m6 16v-7m4 7H3",
  list: "M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01",
  play: "M7 5.5v13l11-6.5-11-6.5Z",
  download: "M12 4v11m0 0 4-4m-4 4-4-4M5 20h14",
  trash: "M4 7h16M10 11v6m4-6v6M6 7l1 13h10l1-13M9 7V4h6v3",
  refresh: "M20 11a8 8 0 0 0-14.9-3.5M4 4v4h4m-4 5a8 8 0 0 0 14.9 3.5M20 20v-4h-4",
  chevron: "m9 6 6 6-6 6",
  alert: "M12 9v4m0 3.5h.01M10.3 4.3 2.6 18a2 2 0 0 0 1.7 3h15.4a2 2 0 0 0 1.7-3L13.7 4.3a2 2 0 0 0-3.4 0Z",
  inbox: "M3 13h5l1.5 3h5L16 13h5M5 5h14l2 8v6H3v-6l2-8Z",
  open: "M14 4h6v6m0-6-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5",
  pause: "M8 5v14M16 5v14",
  back: "m15 6-6 6 6 6",
  skipBack: "M6 5v14M18 6l-8 6 8 6V6Z",
  skipForward: "M18 5v14M6 6l8 6-8 6V6Z",
  maximize: "M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5",
};

export default function Icon({ name, size = 18, label, className = "" }) {
  return (
    <svg
      className={className}
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : "true"}
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
