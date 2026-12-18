import { useState } from "react";

export default function Frame({
  src,
  alt,
  full = false,
}: {
  src?: string | null;
  alt: string;
  full?: boolean;
}) {
  const [broken, setBroken] = useState("");
  const local = src?.startsWith("/kitchen-") || src?.startsWith("/halwa.png");
  const source = local ? src?.split("#")[0] : src;
  const display = local && broken === source ? "/halwa.png" : source;
  if (!display || broken === display || (local && broken === "/halwa.png"))
    return (
      <span className="grid aspect-video place-items-center bg-background text-xs">
        Frame unavailable
      </span>
    );
  const crop = local && src?.split("#crop=")[1];
  const [zoom, x, y] = crop ? crop.split(",").map(Number) : [1, 50, 50];
  const focus = x + "% " + y + "%";
  // Leave signed URLs and real video frames unchanged.
  const image = (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      className={"block w-full rounded-lg" + (full ? " object-contain" : "")}
      alt={alt}
      src={display}
      style={
        local && !full
          ? {
              objectPosition: focus,
              transformOrigin: focus,
              transform: "scale(" + zoom + ")",
            }
          : undefined
      }
      onError={() => setBroken(display)}
    />
  );
  return local && !full ? <span className="photo-crop">{image}</span> : image;
}
