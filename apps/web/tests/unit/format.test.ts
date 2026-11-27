import { describe, expect, it } from "vitest";
import { md, pct, short, usd } from "../../lib/format";

describe("display formatting", () => {
  it("renders missing values as an em dash, never as 0", () => {
    expect(usd(null)).toBe("—");
    expect(usd(undefined)).toBe("—");
    expect(pct(null)).toBe("—");
    expect(short(null)).toBe("—");
  });
  it("formats money and ratios", () => {
    expect(usd(0.12345)).toBe("$0.1235");
    expect(usd(2, 2)).toBe("$2.00");
    expect(pct(0.973)).toBe("97.3%");
    expect(short("1945733f-9308-4942-9b8f-c3c29d4ec14d")).toBe("1945733f");
  });
});

describe("md() deliverable renderer", () => {
  it("escapes HTML so model or document output cannot inject markup (XSS)", () => {
    const out = md('<img src=x onerror="alert(1)"><script>alert(2)</script>');
    expect(out).not.toContain("<img");
    expect(out).not.toContain("<script");
    expect(out).toContain("&lt;script&gt;");
    expect(out).toContain("&quot;alert(1)&quot;");
  });
  it("renders headings, bullets, emphasis and citation markers", () => {
    const out = md("# Title\n- **one** [S1]\n- `two`\n\nplain");
    expect(out).toBe('<h3>Title</h3><ul><li><strong>one</strong> <sup class="text-accent font-mono">[S1]</sup></li><li><code>two</code></li></ul><p>plain</p>');
  });
});
