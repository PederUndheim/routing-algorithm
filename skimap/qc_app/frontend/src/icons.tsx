/** The few icons the app uses, inline so there is no icon font to load. */

const Svg = ({ children, size = 20 }: { children: React.ReactNode; size?: number }) => (
  <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor"
       strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    {children}
  </svg>
);

export const ChevronLeft = () => <Svg size={26}><path d="M15 18l-6-6 6-6" /></Svg>;
export const ChevronRight = () => <Svg size={26}><path d="M9 18l6-6-6-6" /></Svg>;
export const ListIcon = () => <Svg><path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01" /></Svg>;
export const CloseIcon = () => <Svg><path d="M18 6L6 18M6 6l12 12" /></Svg>;
export const KeyboardIcon = () => (
  <Svg>
    <rect x="2" y="5" width="20" height="14" rx="2.5" />
    <path d="M6 9h.01M10 9h.01M14 9h.01M18 9h.01M6 13h.01M18 13h.01M9 15.5h6" />
  </Svg>
);
export const CheckIcon = ({ size = 16 }: { size?: number }) => <Svg size={size}><path d="M20 6L9 17l-5-5" /></Svg>;
