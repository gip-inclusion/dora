export function generateOutboundNexusAutoLoginUrl(url: URL | string) {
  return `/nexus/auto-login/?next=${encodeURIComponent(url.toString())}`;
}
