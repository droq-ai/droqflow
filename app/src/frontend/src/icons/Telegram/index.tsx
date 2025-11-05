import React, { forwardRef } from "react";
import TelegramSVG from "./Telegram.jsx";

export const TelegramIcon = forwardRef<
  SVGSVGElement,
  React.PropsWithChildren<{}>
>((props, ref) => {
  return <TelegramSVG ref={ref} {...props} />;
});

