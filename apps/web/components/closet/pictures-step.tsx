import { Button } from "@/components/ui/button";

/** The consent question. Both answers look alike, neither is preselected, and skipping is a no. */
export function PicturesStep({
  disabled,
  onChoose,
  onSkip,
}: {
  disabled: boolean;
  onChoose(keep: boolean): void;
  onSkip(): void;
}) {
  return (
    <div className="flex w-full flex-col items-center gap-4 text-center">
      <p className="max-w-md text-sm text-muted">
        They make outfits easier to see. You can delete them any time.
      </p>
      <p className="max-w-md text-sm text-muted">
        These are cut-outs of each garment. Your photos are deleted either way.
      </p>
      <div className="flex w-full flex-col gap-3 sm:flex-row sm:justify-center">
        <Button disabled={disabled} onClick={() => onChoose(true)}>
          Yes, keep them
        </Button>
        <Button disabled={disabled} onClick={() => onChoose(false)}>
          No, don&apos;t keep them
        </Button>
      </div>
      <Button variant="quiet" disabled={disabled} onClick={onSkip}>
        Skip
      </Button>
    </div>
  );
}
