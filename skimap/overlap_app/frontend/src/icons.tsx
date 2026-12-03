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
export const ExpandIcon = () => <Svg><path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" /></Svg>;
export const CollapseIcon = () => <Svg><path d="M9 4v5H4M15 4v5h5M9 20v-5H4M15 20v-5h5" /></Svg>;
export const KeyboardIcon = () => (
  <Svg>
    <rect x="2" y="5" width="20" height="14" rx="2.5" />
    <path d="M6 9h.01M10 9h.01M14 9h.01M18 9h.01M6 13h.01M18 13h.01M9 15.5h6" />
  </Svg>
);
export const CheckIcon = ({ size = 16 }: { size?: number }) => <Svg size={size}><path d="M20 6L9 17l-5-5" /></Svg>;
export const DoubtIcon = () => (
  <Svg size={18}><circle cx="12" cy="12" r="9.5" /><path d="M9.2 9.2a3 3 0 015.6 1.3c0 2-2.8 2.5-2.8 4M12 17.5h.01" /></Svg>
);
export const FlagIcon = () => <Svg size={18}><path d="M5 21V4m0 0h11l-2 4 2 4H5" /></Svg>;
export const MinusIcon = () => <Svg size={18}><path d="M5 12h14" /></Svg>;
export const PlusIcon = () => <Svg size={18}><path d="M12 5v14M5 12h14" /></Svg>;
/** A route with a new point on it. */
export const MidpointIcon = () => (
  <Svg size={18}><path d="M4 20c3-6 5-8 8-8s5-2 8-8" /><circle cx="12" cy="12" r="2.6" fill="currentColor" /></Svg>
);
/** A map pin: where the tour ends. */
export const EndpointIcon = () => (
  <Svg size={18}><path d="M12 21s-6-5.6-6-11a6 6 0 0 1 12 0c0 5.4-6 11-6 11z" /><circle cx="12" cy="10" r="2" /></Svg>
);
/** One route forking into two. */
/** Three dots: something else. */
export const OtherIcon = () => (
  <Svg size={18}><circle cx="5" cy="12" r="1.4" fill="currentColor" /><circle cx="12" cy="12" r="1.4" fill="currentColor" /><circle cx="19" cy="12" r="1.4" fill="currentColor" /></Svg>
);
/** A bin: delete the corridor. */
export const TrashIcon = () => (
  <Svg size={18}><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3" /></Svg>
);
export const SplitIcon = () => <Svg size={18}><path d="M12 21v-8M12 13L6 4M12 13l6-9" /></Svg>;
/** Scissors: cut away a variant or part of the corridor. */
export const TrimIcon = () => (
  <Svg size={18}><circle cx="6" cy="6" r="3" /><circle cx="6" cy="18" r="3" /><path d="M20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12" /></Svg>
);
