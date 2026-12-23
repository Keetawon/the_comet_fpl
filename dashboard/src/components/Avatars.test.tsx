import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { legacyPlayerPhotoUrl, playerPhotoUrl } from "@/lib/images";
import { PlayerPhoto } from "./Avatars";

const code = 141746;
const cdn = "https://resources.premierleague.com/premierleague25/photos/players";

describe("player photos", () => {
  it("uses square CDN assets through 40 CSS px and portraits above 40", () => {
    expect(playerPhotoUrl(code, 28)).toBe(`${cdn}/40x40/${code}.png`);
    expect(playerPhotoUrl(code, 40)).toBe(`${cdn}/40x40/${code}.png`);
    expect(playerPhotoUrl(code, 41)).toBe(`${cdn}/110x140/${code}.png`);
  });

  it("tries the square, portrait and legacy photos before the monogram", () => {
    const { container } = render(<PlayerPhoto code={code} name="Bukayo Saka" />);
    const photo = () => container.querySelector("img")!;
    expect(photo()).toHaveAttribute("src", `${cdn}/40x40/${code}.png`);
    fireEvent.error(photo());
    expect(photo()).toHaveAttribute("src", `${cdn}/110x140/${code}.png`);
    fireEvent.error(photo());
    expect(photo()).toHaveAttribute("src", legacyPlayerPhotoUrl(code));
    fireEvent.error(photo());
    expect(photo()).toBeNull();
    expect(screen.getByText("BU")).toBeVisible();
  });

  it("uses the portrait first for a large avatar and resets on a player or size change", () => {
    const { container, rerender } = render(<PlayerPhoto code={code} name="Saka" size="lg" />);
    const photo = () => container.querySelector("img")!;
    expect(photo()).toHaveAttribute("src", `${cdn}/110x140/${code}.png`);
    fireEvent.error(photo());
    expect(photo()).toHaveAttribute("src", legacyPlayerPhotoUrl(code));
    rerender(<PlayerPhoto code={code} name="Saka" />);
    expect(photo()).toHaveAttribute("src", `${cdn}/40x40/${code}.png`);
    fireEvent.error(photo());
    rerender(<PlayerPhoto code={10} name="Other" />);
    expect(photo()).toHaveAttribute("src", `${cdn}/40x40/10.png`);
  });
});
