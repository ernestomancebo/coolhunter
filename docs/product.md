# Product

Coolhunter is a personal shopper you chat with. It remembers your sizes, budget and colours, and it is live at [https://www.coolhunter.app](https://www.coolhunter.app). The public landing page is at `/`, and the privacy notice at `/privacy`; how they are served is in [app.md](app.md).

The words used here (profile, fact, colour study, hunt) mean what [GLOSSARY.md](../GLOSSARY.md) says they mean.

## What Coolhunter does today

Sign-up is behind a waitlist. The site runs Clerk in waitlist mode with restricted sign-up, so the owner decides who gets in. You can join the waitlist from the site, and people who are let in sign in with their account.

**Your profile.** Tell Coolhunter facts about yourself in the chat and it keeps them. It knows these facts:

- your sizes, by kind of garment
- your measurements: height, chest, waist, hips and inseam
- your budget and its currency
- whether you want the exact item or the same style
- your colour season

If you give a budget with no currency ("under 80"), it uses the currency of the budget it already has. If it has none, it asks which currency you mean. You can change a fact or drop one ("forget my sizes") at any time. Facts you state while asking for something else are offered for saving, and nothing is saved until you say yes.

**A colour study.** Ask Coolhunter to find your colours. It asks you to send one selfie holding a sheet of white paper, asks whether you wear gold or silver jewellery and whether you tan, measures the photo, and tells you your season. When you confirm, the season joins your profile. You can cancel or start again at any step. The selfie is deleted as soon as it is measured.

**Your conversations.** The web app lists your conversations. You can start a new one or delete one. Photos upload from your browser, and the app takes a selfie only when the colour study is waiting for one.

**Help and forget me.** Ask for help and it says what it can do today. Say "forget me" and it asks you to confirm, then deletes your profile, your colour study, your conversations and every photo you sent. You can also ask it to forget one detail.

**Searching for clothes and outfit photos are not live yet.** Ask it to find something, pick one, revise a search or correct a result, and it says that searching arrives in the next update. Send a photo of an outfit and it says the same. It does not search, and it does not read the photo.

How each message is routed to these abilities is in [agent.md](agent.md#architecture-today). How the web app serves them is in [app.md](app.md).

## Coming next

No dates are promised. In rough order:

- **Searching for clothes with your facts applied.** Coolhunter will search a structured catalog, the Shopify Global Catalog, in place of Google Shopping, and apply your sizes, budget and colours.
- **One lasting conversation.** Today each conversation stands alone. The plan is one conversation that goes on, with hunts you keep working on over time. See issues [#3](https://github.com/ernestomancebo/coolhunter/issues/3) and [#30](https://github.com/ernestomancebo/coolhunter/issues/30).
- **A model-led agent.** A model that chooses what to do on each turn, in place of the fixed routing used now. It is designed but not live; see [the design](agent.md#the-model-led-agent-designed-not-live).
- **Outfit photo matching.** Send a photo of an outfit and get similar items for each garment. The research is in [experiments.md](experiments.md).
- **Later, and deferred:** Keiki as a second channel, and a gift advisor.

## Privacy

Coolhunter keeps your profile until you change or delete it, deletes an idle conversation after 30 days and never keeps a selfie; [Memory](agent.md#memory) lists what it keeps and for how long. Saying "forget me" deletes everything it keeps about you, after you confirm. What goes to a hosted model, and under which terms, is set out in [ADR 0007](adr/0007-chat-text-goes-to-a-hosted-model-and-memory-is-kept-30-days.md), [ADR 0008](adr/0008-selfie-passes-through-private-blob.md) and [ADR 0009](adr/0009-hosted-multi-user-shopper.md).
