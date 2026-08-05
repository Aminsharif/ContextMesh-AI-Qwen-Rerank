export function KnowledgeLogoSVG({
  className,
  width,
  height,
}: {
  width?: number;
  height?: number;
  className?: string;
}) {
  return (
    <svg
      width={width}
      height={height}
      viewBox="0 0 98 51"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
    >
      {/* Background (same as your current one) */}
      <rect
        x="0.8"
        y="0.4"
        width="97"
        height="50"
        rx="25"
        fill="#264849"
      />

      {/* Document */}
      <rect x="24" y="14" width="20" height="24" rx="3" fill="white"/>

      <line x1="28" y1="20" x2="40" y2="20" stroke="#264849" strokeWidth="2"/>
      <line x1="28" y1="25" x2="40" y2="25" stroke="#264849" strokeWidth="2"/>
      <line x1="28" y1="30" x2="36" y2="30" stroke="#264849" strokeWidth="2"/>

      {/* Vector Nodes */}
      <circle cx="60" cy="18" r="4" fill="#00A8A8"/>
      <circle cx="72" cy="26" r="4" fill="#00A8A8"/>
      <circle cx="60" cy="34" r="4" fill="#00A8A8"/>

      {/* Connections */}
      <line x1="44" y1="24" x2="56" y2="18" stroke="#00A8A8" strokeWidth="2"/>
      <line x1="44" y1="26" x2="68" y2="26" stroke="#00A8A8" strokeWidth="2"/>
      <line x1="44" y1="30" x2="56" y2="34" stroke="#00A8A8" strokeWidth="2"/>
    </svg>
  );
}

