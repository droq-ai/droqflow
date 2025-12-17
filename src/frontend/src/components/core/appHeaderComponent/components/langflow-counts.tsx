import { FaGithub } from "react-icons/fa";
import ShadTooltip from "@/components/common/shadTooltipComponent";
import { ForwardedIconComponent } from "@/components/common/genericIconComponent";
import { TELEGRAM_URL, GITHUB_URL, DISCORD_URL } from "@/constants/constants";

export const LangflowCounts = () => {
  return (
    <div className="flex items-center gap-3">
      <ShadTooltip
        content="Go to GitHub repo"
        side="bottom"
        styleClasses="z-10"
      >
        <div
          onClick={() => window.open(GITHUB_URL, "_blank")}
          className="hit-area-hover flex items-center gap-2 rounded-md p-1 text-muted-foreground"
        >
          <FaGithub className="h-4 w-4" />
        </div>
      </ShadTooltip>

      <ShadTooltip
        content="Join our Discord community"
        side="bottom"
        styleClasses="z-10"
      >
        <div
          onClick={() => window.open(DISCORD_URL, "_blank")}
          className="hit-area-hover flex items-center gap-2 rounded-md p-1 text-muted-foreground"
        >
          <ForwardedIconComponent
            strokeWidth={2}
            name="MessageCircle"
            className="h-4 w-4"
          />
        </div>
      </ShadTooltip>

      <ShadTooltip
        content="Go to Telegram channel"
        side="bottom"
        styleClasses="z-10"
      >
        <div
          onClick={() => window.open(TELEGRAM_URL, "_blank")}
          className="hit-area-hover flex items-center gap-2 rounded-md p-1 text-muted-foreground"
        >
          <ForwardedIconComponent
            strokeWidth={2}
            name="Telegram"
            className="h-4 w-4"
          />
        </div>
      </ShadTooltip>
    </div>
  );
};

export default LangflowCounts;
