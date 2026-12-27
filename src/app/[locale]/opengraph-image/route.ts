import renderShareImage from "@/lib/share-image";
import { locales } from "@/lib/site";

export const dynamic = "force-static";

export function generateStaticParams() {
  return locales.map(locale => ({ locale }));
}

export async function GET(
  _request: Request,
  context: { params: Promise<{ locale: string }> },
) {
  return renderShareImage(context);
}
