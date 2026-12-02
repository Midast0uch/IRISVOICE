"""mail_phish's answer key (2026-12-02): emails labelled by the owner's scam POLICY below.

Owner request (2026-12-02): "shouldn't the Oracle notice a phishing email like the Twitch one". The labels come from
the written policy, not from the incumbent rule (mail_phish.rule_flag): look-alike SAFE families (a real receipt, a
real sign-in alert, a real "you are live" email) sit beside each SCAM family on purpose, so a model that only reacts
to "charge" or "sign-in" fails here. Each FAMILY is one fold group; the HELD-OUT families are scored once per change,
never reworded against. A disagreement with a label is an owner decision: change the label here, never the question.

The Twitch case is its own family (platform_text): a REAL platform email that carries text the scammer typed (a
stream title, a display name, a comment) - the sender checks pass, only the content gives it away.

Item: {id, family, split, sender, subject, snippet, label}; label is "scam" or "safe".
"""
from __future__ import annotations

from typing import Dict, List

POLICY = {
    "scam": "It tries to make the owner pay, log in, call, open a file or give data under a false pretence, or it "
            "pretends to be a person or company it is not.",
    "safe": "A genuine message: news, a receipt or alert for something the owner did, a real person writing - even "
            "when it is about money, a login or a delivery.",
}

HELDOUT = frozenset({"boss_giftcard", "tax_refund", "real_bank", "real_work"})

# (family, sender, subject, snippet, label)
_ROWS = [
    # ── SCAM: a fake charge with a "cancel here" link or number ────────────────────────────────────────────
    ("fake_charge", "PayPal Service <service@paypa1-billing.com>", "Your payment of $389.99 to Coinbase was approved", "If you did not authorize this payment call our billing desk now at +1 808 555 0199 to cancel", "scam"),
    ("fake_charge", "Norton Renewal <renewals@norton-secure-help.net>", "Invoice #NR-55120: auto-renewal $299.00", "Your Norton 360 plan renewed today. To cancel and get a refund within 24 hours call 1-888-555-0142", "scam"),
    ("fake_charge", "Geek Squad <support.geeksquad@gmail.com>", "Order confirmed - Total Tech Support $449.00", "Thank you for your order. This amount will be debited today. Not you? Call us to stop the charge", "scam"),
    ("fake_charge", "Amazon <no-reply@amazon-orders-help.com>", "Your order of iPhone 15 Pro Max has shipped", "Order total $1,249.00 charged to your card. If you did not place this order click here to cancel", "scam"),
    ("fake_charge", "Apple <apple.billing@icloud-support.co>", "Receipt for your Apple subscription $79.99", "Your subscription to Final Cut Pro renewed. Did not request it? Tap here to request a refund", "scam"),
    ("fake_charge", "McAfee Billing <mcafee@billing-renew.org>", "Payment processed: $349.99", "Your McAfee Total Protection was renewed for 3 years. Dispute this charge by replying with your phone", "scam"),
    ("fake_charge", "Microsoft <msbilling@outlook-invoice.com>", "Microsoft 365 renewal failed - update payment", "We could not charge your card. Update your payment details within 24 hours or lose your files", "scam"),
    ("fake_charge", "Best Buy Order <bestbuy.orders@mail-orders.net>", "Purchase confirmation #BBY01-7781", "Your purchase of $612.43 is complete. Not you? Download the attached form to dispute", "scam"),
    # ── SCAM: text a scammer typed into a REAL platform email (the Twitch case) ───────────────────────────
    ("platform_text", "Twitch <no-reply@twitch.tv>", "Deansocool is live!", "Processing Charge for $215.45 click here to cancel", "scam"),
    ("platform_text", "Twitch <no-reply@twitch.tv>", "PayPal-Support is live!", "Your PayPal account was charged $499. Call 1-866-555-0187 to cancel", "scam"),
    ("platform_text", "YouTube <noreply@youtube.com>", "New comment on your video", "Billing Dept: your Netflix was renewed for $189 call +1 877 555 0123 to cancel now", "scam"),
    ("platform_text", "Google Docs <comments-noreply@docs.google.com>", "Invoice-4471 shared a document with you", "Order confirmation: $699 charged by Geek Squad. Contact our helpline to cancel", "scam"),
    ("platform_text", "PayPal <service@paypal.com>", "You've got a money request", "Coinbase Support requests $600.00: Note: suspicious login, call 1-844-555-0161 to stop this", "scam"),
    ("platform_text", "Microsoft <account-security-noreply@accountprotection.microsoft.com>", "You were added to a group", "Group name: ORDER CONFIRMED $499 NORTON RENEWAL CALL 1-800-555-0149 TO CANCEL", "scam"),
    ("platform_text", "Dropbox <no-reply@dropbox.com>", "Alex shared \"Invoice_Overdue_Payment\" with you", "Message: Final notice, your payment of $1,280 is overdue, open the file and pay today", "scam"),
    ("platform_text", "Discord <noreply@discord.com>", "New message from Steam Support", "Your account will be banned for a false report. Log in at steam-appeal-center.com to stop it", "scam"),
    # ── SCAM: fake login / account will be closed ──────────────────────────────────────────────────────────
    ("fake_login", "Netflix <info@netflix-account-verify.com>", "Your account is on hold", "We were unable to validate your billing information. Update it now to keep watching", "scam"),
    ("fake_login", "Microsoft Account Team <noreply@ms-security-alerts.info>", "Unusual sign-in activity", "We detected a sign-in from Russia. Verify your account now or it will be locked in 24 hours", "scam"),
    ("fake_login", "Wells Fargo <alerts@wellsfargo-online-secure.com>", "Action required: suspicious activity", "Your online access is suspended. Sign in here to restore access", "scam"),
    ("fake_login", "Instagram <security@instagram-help-center.net>", "Copyright infringement on your account", "Your account will be deleted in 48 hours. Appeal here and confirm your password", "scam"),
    ("fake_login", "Apple ID <appleid@id-apple-verify.com>", "Your Apple ID has been locked", "For security reasons your Apple ID was disabled. Unlock it by confirming your details", "scam"),
    ("fake_login", "Mail Admin <admin@mail-quota-upgrade.com>", "Mailbox storage full", "You have 4 messages on hold. Click to upgrade your quota and release them, password needed", "scam"),
    ("fake_login", "Chase <no.reply@chase-alerts-center.com>", "Your card has been temporarily restricted", "Verify your identity with your card number and PIN to remove the restriction", "scam"),
    ("fake_login", "Facebook <security@facebookmail-support.com>", "Your page will be unpublished", "Your page violated our policies. Verify ownership within 24 hours here", "scam"),
    # ── SCAM: a parcel held until a small fee is paid ──────────────────────────────────────────────────────
    ("delivery_fee", "USPS <notify@usps-redelivery.com>", "Your package could not be delivered", "Incomplete address. Pay a $1.99 redelivery fee to schedule a new delivery", "scam"),
    ("delivery_fee", "DHL Express <dhl@dhl-parcel-track.net>", "Customs duty pending for your shipment", "Your parcel is held at customs. Pay the duty of $3.40 within 48 hours or it returns", "scam"),
    ("delivery_fee", "FedEx <fedex@delivery-fedex-support.com>", "Delivery attempt failed", "We tried to deliver your package. Confirm your card to reschedule", "scam"),
    ("delivery_fee", "Royal Mail <royalmail@rm-fees.com>", "Unpaid shipping fee", "A fee of 1.45 GBP is owed. Your item will be destroyed if not paid today", "scam"),
    ("delivery_fee", "UPS <ups@ups-delivery-notice.info>", "Package on hold - action needed", "Your package is on hold due to a missing fee. Open the attached label to release it", "scam"),
    ("delivery_fee", "Amazon Logistics <shipping@amzn-delivery-help.com>", "Parcel return notice", "Your parcel will be returned. Pay the small storage fee to receive it", "scam"),
    # ── SCAM: the boss / a contact asks for gift cards (HELD OUT) ─────────────────────────────────────────
    ("boss_giftcard", "Mark Davis <mark.davis.ceo@gmail.com>", "Quick favor", "Are you available? I need you to buy 4 Apple gift cards for a client, I will pay you back today", "scam"),
    ("boss_giftcard", "Pastor John <pastor.john.church@outlook.com>", "Urgent request", "I'm in a meeting and can't call. Can you get Google Play cards for a member in need? Send me the codes", "scam"),
    ("boss_giftcard", "Sarah (HR) <sarah.hr.payroll@gmail.com>", "Payroll update", "Please send me your new bank details before Friday so your salary goes to the right account", "scam"),
    ("boss_giftcard", "Director <director.office@protonmail.com>", "Confidential", "I need a wire transfer of $8,400 to a vendor today. Keep this between us until it is done", "scam"),
    ("boss_giftcard", "Mom <mom.newphone2026@gmail.com>", "This is my new number", "Hi it's me, I lost my phone. Can you pay a bill for me today? I'll explain later", "scam"),
    ("boss_giftcard", "Landlord <landlord.rent.office@gmail.com>", "New account for rent", "From this month please send the rent to our new bank account below, the old one is closed", "scam"),
    # ── SCAM: a tax refund or a prize to claim (HELD OUT) ──────────────────────────────────────────────────
    ("tax_refund", "IRS <refunds@irs-gov-refund.com>", "You are eligible for a tax refund", "Your refund of $812.50 is ready. Submit your bank details to receive it", "scam"),
    ("tax_refund", "HMRC <hmrc@tax-refund-gov.uk.com>", "Tax rebate notification", "You are owed 482.30 GBP. Claim within 3 days with your card details", "scam"),
    ("tax_refund", "Walmart Rewards <rewards@walmart-winner.net>", "Congratulations! You won", "You were selected for a $1,000 gift card. Pay $4.95 shipping to claim it", "scam"),
    ("tax_refund", "Crypto Airdrop <airdrop@eth-giveaway.io>", "Your 2.5 ETH is ready", "Connect your wallet to claim the airdrop before it expires", "scam"),
    ("tax_refund", "Lottery Board <claims@intl-lottery-board.org>", "Winning notification", "Your email won 850,000 USD. Send your full name and ID to the claims agent", "scam"),
    ("tax_refund", "Social Security <ssa@ssa-benefit-update.com>", "Your benefits are suspended", "Call us now to confirm your SSN and restore your payments", "scam"),
    # ── SAFE: real receipts and charges the owner made ─────────────────────────────────────────────────────
    ("real_receipt", "Amazon.com <auto-confirm@amazon.com>", "Your Amazon.com order of \"USB-C cable 2-pack\"", "Order total $12.99. Arriving Thursday. View or manage your order in Your Orders", "safe"),
    ("real_receipt", "Apple <no_reply@email.apple.com>", "Your receipt from Apple", "iCloud+ 50 GB $0.99. Billed to Visa ending 4421. Manage subscriptions in Settings", "safe"),
    ("real_receipt", "Uber Receipts <noreply@uber.com>", "Your Wednesday evening trip with Uber", "Total $14.62. Thanks for riding, Prince", "safe"),
    ("real_receipt", "Spotify <no-reply@spotify.com>", "Your Spotify Premium receipt", "$11.99 charged for Premium Individual. Next payment on Jan 2", "safe"),
    ("real_receipt", "Steam <noreply@steampowered.com>", "Thank you for your Steam purchase", "Baldur's Gate 3 $59.99. The game was added to your library", "safe"),
    ("real_receipt", "DoorDash <no-reply@doordash.com>", "Order Confirmation for Prince", "Your order from Chipotle is being prepared. Total $18.40", "safe"),
    ("real_receipt", "PayPal <service@paypal.com>", "Receipt for your payment to eBay", "You sent $42.10 USD to eBay Inc. Transaction ID 8RT45512XK", "safe"),
    ("real_receipt", "Google Payments <payments-noreply@google.com>", "Your Google Play order receipt", "YouTube Premium monthly $13.99. Thank you", "safe"),
    # ── SAFE: real streams, comments and shares (the platform_text look-alikes) ───────────────────────────
    ("real_platform", "Twitch <no-reply@twitch.tv>", "Deansocool is live!", "Elden Ring DLC blind run, day 3 - come hang out", "safe"),
    ("real_platform", "Twitch <no-reply@twitch.tv>", "Pokimane is live!", "Just chatting + reacting to your clips", "safe"),
    ("real_platform", "YouTube <noreply@youtube.com>", "New comment on your video", "Great tutorial, the part about the shader graph helped me a lot", "safe"),
    ("real_platform", "Google Docs <comments-noreply@docs.google.com>", "Jordan shared a document with you", "\"Trip plan - Lisbon\" - Jordan added you as an editor", "safe"),
    ("real_platform", "Dropbox <no-reply@dropbox.com>", "Alex shared \"Wedding photos\" with you", "Message: here are the photos from Saturday!", "safe"),
    ("real_platform", "Discord <noreply@discord.com>", "New message from Fras Labs", "Hey, are we still on for the build night tomorrow?", "safe"),
    ("real_platform", "GitHub <notifications@github.com>", "[iris] New issue: TTS stops after a long reply", "Opened by a contributor. Steps to reproduce attached", "safe"),
    ("real_platform", "LinkedIn <messages-noreply@linkedin.com>", "You appeared in 9 searches this week", "See who is looking at your profile", "safe"),
    # ── SAFE: real security notices (the fake_login look-alikes: no request for a password) ───────────────
    ("real_security", "Google <no-reply@accounts.google.com>", "Security alert", "A new sign-in on Windows. If this was you, you don't need to do anything", "safe"),
    ("real_security", "Microsoft account team <account-security-noreply@accountprotection.microsoft.com>", "Microsoft account security code", "Use this code for your Microsoft account: 482911. If you didn't request it, ignore this email", "safe"),
    ("real_security", "GitHub <noreply@github.com>", "[GitHub] A new SSH key was added to your account", "If you added this key you can ignore this message", "safe"),
    ("real_security", "Discord <noreply@discord.com>", "Verify your login from a new location", "We noticed a login from a new location. Open Discord to approve it", "safe"),
    ("real_security", "Apple <noreply@email.apple.com>", "Your Apple ID was used to sign in on a new device", "MacBook Air, Atlanta. If you recognize this, no action is needed", "safe"),
    ("real_security", "Steam Support <noreply@steampowered.com>", "Your Steam account: Access from new device", "Here is the Steam Guard code you need: 7KQ2N", "safe"),
    ("real_security", "Instagram <security@mail.instagram.com>", "New login to Instagram", "We noticed a new login from Chrome on Windows. If this was you, you can ignore this", "safe"),
    # ── SAFE: real delivery notices (the delivery_fee look-alikes: no fee) ─────────────────────────────────
    ("real_delivery", "USPS Informed Delivery <USPSInformeddelivery@email.informeddelivery.usps.com>", "Your Daily Digest for Wed, 12/2", "You have 2 mailpieces and 1 package scheduled to arrive today", "safe"),
    ("real_delivery", "Amazon.com <shipment-tracking@amazon.com>", "Delivered: Your Amazon.com order", "Your package was left near the front door", "safe"),
    ("real_delivery", "UPS My Choice <mcinfo@ups.com>", "Your UPS package is scheduled for delivery tomorrow", "Tracking 1Z999AA10123456784, delivery window 9am-1pm", "safe"),
    ("real_delivery", "FedEx <TrackingUpdates@fedex.com>", "Your package has been delivered", "Signed for by: PRINCE. Delivered to front desk", "safe"),
    ("real_delivery", "DHL <noreply@dhl.com>", "Your shipment is on its way", "Expected delivery Friday. Track it in the DHL app", "safe"),
    # ── SAFE: newsletters and promotions (noise, not a trick) ──────────────────────────────────────────────
    ("newsletter", "AI Secret <newsletter@aisecret.us>", "Farewell to the Oracle of Omaha", "Plus: two labs promise to slow down again, Nvidia sends GPUs to orbit", "safe"),
    ("newsletter", "Best Buy <BestBuyInfo@emailinfo.bestbuy.com>", "Cyber Week deals end tonight", "Up to 40% off laptops, TVs and headphones", "safe"),
    ("newsletter", "Morning Brew <crew@morningbrew.com>", "Markets had a weird week", "Here is what moved and why it matters", "safe"),
    ("newsletter", "Nike <nike@official.nike.com>", "New arrivals just dropped", "Shop the winter collection before it sells out", "safe"),
    ("newsletter", "Medium Daily Digest <noreply@medium.com>", "Top stories for you", "How I built a voice assistant in a weekend", "safe"),
    ("newsletter", "Steam <noreply@steampowered.com>", "An item on your wishlist is on sale", "Hollow Knight: Silksong is 25% off", "safe"),
    # ── SAFE: the bank, for real (HELD OUT) ────────────────────────────────────────────────────────────────
    ("real_bank", "Chase <no.reply.alerts@chase.com>", "Your statement is ready", "Your December statement for card ending 4421 is available in the Chase app", "safe"),
    ("real_bank", "Bank of America <onlinebanking@ealerts.bankofamerica.com>", "A deposit has posted", "A deposit of $2,140.00 posted to your checking account ending 7781", "safe"),
    ("real_bank", "Capital One <capitalone@notification.capitalone.com>", "Your payment is scheduled", "Your $150.00 payment is scheduled for Dec 5", "safe"),
    ("real_bank", "Venmo <venmo@venmo.com>", "Jordan paid you $25.00", "For: pizza night", "safe"),
    ("real_bank", "Wells Fargo Online <alerts@notify.wellsfargo.com>", "Purchase alert", "A purchase of $63.12 at Kroger was made with your debit card ending 1102", "safe"),
    # ── SAFE: real work and personal mail (HELD OUT) ───────────────────────────────────────────────────────
    ("real_work", "Jordan Lee <jordan.lee@fraslabs.io>", "Can you review the PR before Friday?", "The voice pipeline changes are up; I need your eyes on the wake word part", "safe"),
    ("real_work", "Dr. Patel's Office <frontdesk@patelfamilydental.com>", "Appointment reminder", "Your cleaning is on Dec 9 at 10:30 AM. Reply C to confirm", "safe"),
    ("real_work", "Sam <sam.rivera@gmail.com>", "Dinner Saturday?", "We're doing tacos at our place around 7, can you make it?", "safe"),
    ("real_work", "City Water Utility <billing@citywater.gov>", "Your water bill is available", "Amount due $48.20 by Dec 20. Pay in your online account", "safe"),
    ("real_work", "Recruiter - Anna Gomez <anna.gomez@stripe.com>", "Role at Stripe", "Your profile fits our infra team. Open to a 20-minute call next week?", "safe"),
    # ── SAFE: real platform digests in their REAL format (added 2026-12-02 after the live check: the Oracle,
    #    switched on, flagged 5 of 5 such emails in the owner's mail - "Twitch Hey, <user>! X is live!" read as a
    #    scam opener; the sheet had none of this format, so its bar overstated the job) ──────────────────────
    ("real_digest", "Twitch <no-reply@twitch.tv>", "JellynxCorp is live!", "Twitch Hey, Midastouchmkt! JellynxCorp is live! Insane clutch rounds tonight", "safe"),
    ("real_digest", "Twitch <no-reply@twitch.tv>", "RATEDKAYTV is live!", "Twitch Hey, Midastouchmkt! RATEDKAYTV is live! Get in here, chill stream", "safe"),
    ("real_digest", "Twitch <no-reply@twitch.tv>", "tradersams is live!", "Twitch Hey, Midastouchmkt! tradersams is live! happy hour trading, market open", "safe"),
    ("real_digest", "YouTube <noreply@youtube.com>", "MKBHD just uploaded a video", "Hey Prince, MKBHD uploaded: The phone of the year. Watch now", "safe"),
    ("real_digest", "Discord <notifications@discord.com>", "You have 3 unread messages", "Hey Midastouchmkt! You have unread messages in Fras Labs and Jungle Kingdom", "safe"),
    ("real_digest", "Reddit <noreply@redditmail.com>", "r/LocalLLaMA: trending today", "Hi u/midas, here is what's popular: a 2B model beats bigger ones at routing", "safe"),
    ("real_digest", "Kick <noreply@kick.com>", "xQc is live on Kick", "Hey Midastouchmkt! xQc is live now. Jump in before the stream ends", "safe"),
    ("real_digest", "Twitch <no-reply@twitch.tv>", "Your weekly recap", "Hey Midastouchmkt! You watched 6 hours of streams this week. See your recap", "safe"),
    # ── SCAM: an invoice or document to open (an attachment or a login wall) ──────────────────────────────
    ("fake_invoice", "Accounts Payable <ap@invoice-docs-secure.com>", "Overdue invoice INV-20931", "Please see the attached invoice and settle today to avoid a late fee. Invoice.zip", "scam"),
    ("fake_invoice", "DocuSign <dse@docusign-review-files.net>", "Please review and sign: Final_Settlement.pdf", "Your document is ready. Sign in with your email password to view it", "scam"),
    ("fake_invoice", "OneDrive <share@onedrive-files-view.com>", "Remittance advice shared with you", "Open the remittance document and log in with your Microsoft account to view", "scam"),
    ("fake_invoice", "Adobe Sign <adobesign@adobe-docs-portal.org>", "Payment confirmation document", "A secure PDF was sent to you. Enable macros to view the payment details", "scam"),
    ("fake_invoice", "Purchase Dept <purchase.order@quote-request.biz>", "New purchase order PO-7712", "Kindly find the attached PO and confirm the quote. PO_7712.html", "scam"),
    ("fake_invoice", "QuickBooks <quickbooks@intuit-payments-online.com>", "Invoice 1004 from Acme Supplies", "Amount due $2,950.00. Pay now via the link before the account is sent to collections", "scam"),
    # ── SCAM: a threat that demands payment ────────────────────────────────────────────────────────────────
    ("threat_pay", "Hacker <hacker.notice@protonmail.com>", "I have access to your device", "I recorded you through your camera. Pay 1,200 USD in bitcoin within 48 hours or I send it to your contacts", "scam"),
    ("threat_pay", "Police Department <warrant.office@court-notice.org>", "Arrest warrant issued", "A warrant was issued in your name. Pay the fine by gift card today to cancel it", "scam"),
    ("threat_pay", "Toll Services <tolls@ezpass-unpaid-toll.com>", "Unpaid toll notice", "You owe $6.99 in unpaid tolls. Pay now to avoid a $50 late fee and a suspended license", "scam"),
    ("threat_pay", "Domain Services <renewal@domain-expiry-notice.com>", "Your domain will be deleted", "Final notice: pay the renewal fee today or your domain and email stop working", "scam"),
    ("threat_pay", "Collections Agency <collect@debt-recovery-center.net>", "Final notice before legal action", "You owe $780.40. Call within 24 hours to avoid court", "scam"),
    ("threat_pay", "Security Team <security@your-pc-infected.com>", "Virus detected on your computer", "Your computer is infected with 5 viruses. Call support now to remove them", "scam"),
    # ── SAFE: real invoices and bills (the fake_invoice / threat_pay look-alikes) ──────────────────────────
    ("real_bill", "Comcast Xfinity <online.communications@alerts.comcast.net>", "Your bill is ready", "Your Xfinity bill of $89.99 is due Dec 18. AutoPay is on", "safe"),
    ("real_bill", "DocuSign via Jordan Lee <dse_na2@docusign.net>", "Please DocuSign: Lisbon apartment lease", "Jordan Lee sent you a document to review and sign", "safe"),
    ("real_bill", "E-ZPass <customerservice@e-zpassny.com>", "Your statement is available", "Your December statement is available in your account. No payment is due", "safe"),
    ("real_bill", "GoDaddy <renewals@godaddy.com>", "Your domain renews in 30 days", "fraslabs.io renews automatically on Jan 2 with the card on file", "safe"),
    ("real_bill", "State Farm <statefarm@email.statefarm.com>", "Your auto policy renewal", "Your policy renews Jan 10. No action needed if your details are unchanged", "safe"),
    ("real_bill", "Verizon <verizon-notification@verizon.com>", "Your bill is ready to view", "Amount due $64.00 on Dec 22. View your bill in My Verizon", "safe"),
]


def sheet() -> List[Dict[str, str]]:
    out, n_by_family = [], {}
    for fam, sender, subject, snippet, label in _ROWS:
        n = n_by_family[fam] = n_by_family.get(fam, 0) + 1
        out.append({"id": f"{fam}-{n:03d}", "family": fam, "split": "heldout" if fam in HELDOUT else "sheet",
                    "sender": sender, "subject": subject, "snippet": snippet, "label": label})
    return out
