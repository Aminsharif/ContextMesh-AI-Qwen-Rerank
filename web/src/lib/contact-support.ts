import { toast } from "sonner";

const CONTACT_SITE = "aminsharif.com";
const CONTACT_URL = "https://aminsharif.com";

/**
 * Show a message telling the user that configuration changes are handled by
 * aminsharif.com and must be requested through the site.
 */
export function showContactSupportMessage(action: string, subject: string) {
  toast.info(`Contact ${CONTACT_SITE}`, {
    description: `${action} ${subject} is managed by ${CONTACT_SITE}. Please contact us at ${CONTACT_SITE} to make this change.`,
    duration: 8000,
    action: {
      label: `Visit ${CONTACT_SITE}`,
      onClick: () => window.open(CONTACT_URL, "_blank", "noopener,noreferrer"),
    },
  });
}
