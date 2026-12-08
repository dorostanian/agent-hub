// Slack-style `:shortcode:` emoji for the composer. A compact bundled list (no dependency):
// "name emoji" pairs, the most used first so they lead the suggestions.
const LIST = `
smile 😄 grinning 😀 grin 😁 joy 😂 rofl 🤣 laughing 😆 sweat_smile 😅 wink 😉 blush 😊 slightly_smiling_face 🙂
upside_down_face 🙃 heart_eyes 😍 star_struck 🤩 kissing_heart 😘 yum 😋 stuck_out_tongue 😛 stuck_out_tongue_winking_eye 😜
zany_face 🤪 money_mouth_face 🤑 hugs 🤗 thinking 🤔 shushing_face 🤫 zipper_mouth_face 🤐 raised_eyebrow 🤨
neutral_face 😐 expressionless 😑 no_mouth 😶 smirk 😏 unamused 😒 roll_eyes 🙄 grimacing 😬 relieved 😌 pensive 😔
sleepy 😪 sleeping 😴 mask 😷 nerd_face 🤓 sunglasses 😎 partying_face 🥳 confused 😕 worried 😟 slightly_frowning_face 🙁
open_mouth 😮 hushed 😯 astonished 😲 flushed 😳 pleading_face 🥺 cry 😢 sob 😭 scream 😱 confounded 😖 disappointed 😞
sweat 😓 weary 😩 tired_face 😫 yawning_face 🥱 triumph 😤 rage 😡 angry 😠 skull 💀 poop 💩 clown_face 🤡 ghost 👻
alien 👽 robot 🤖 smiley_cat 😺 see_no_evil 🙈 hear_no_evil 🙉 speak_no_evil 🙊 exploding_head 🤯 face_with_monocle 🧐
melting_face 🫠 saluting_face 🫡 face_palm 🤦 shrug 🤷 innocent 😇 cowboy_hat_face 🤠 hot_face 🥵 cold_face 🥶
dizzy_face 😵 nauseated_face 🤢 sneezing_face 🤧 smiling_imp 😈
thumbsup 👍 +1 👍 thumbsdown 👎 -1 👎 ok_hand 👌 pinched_fingers 🤌 v ✌️ crossed_fingers 🤞 metal 🤘 call_me_hand 🤙
point_left 👈 point_right 👉 point_up 👆 point_down 👇 wave 👋 raised_hand ✋ hand 🖐️ vulcan_salute 🖖 clap 👏
raised_hands 🙌 open_hands 👐 handshake 🤝 pray 🙏 muscle 💪 writing_hand ✍️ fist 👊 punch 👊 eyes 👀 eye 👁️ brain 🧠
heart ❤️ orange_heart 🧡 yellow_heart 💛 green_heart 💚 blue_heart 💙 purple_heart 💜 black_heart 🖤 white_heart 🤍
broken_heart 💔 two_hearts 💕 sparkling_heart 💖 heartpulse 💗 100 💯 boom 💥 collision 💥 dizzy 💫 sweat_drops 💦
fire 🔥 sparkles ✨ star ⭐ star2 🌟 zap ⚡ rainbow 🌈 sunny ☀️ cloud ☁️ umbrella ☔ snowflake ❄️ snowman ⛄ droplet 💧
ocean 🌊 earth_africa 🌍 globe_with_meridians 🌐 moon 🌙 new_moon 🌑 full_moon 🌕 comet ☄️ tornado 🌪️ fog 🌫️
tada 🎉 confetti_ball 🎊 balloon 🎈 gift 🎁 birthday 🎂 christmas_tree 🎄 jack_o_lantern 🎃 trophy 🏆 medal 🏅
first_place_medal 🥇 dart 🎯 game_die 🎲 video_game 🎮 soccer ⚽ basketball 🏀 tennis 🎾 bike 🚲 runner 🏃
coffee ☕ tea 🍵 beer 🍺 beers 🍻 wine_glass 🍷 champagne 🍾 pizza 🍕 hamburger 🍔 fries 🍟 taco 🌮 sushi 🍣
cake 🍰 cookie 🍪 doughnut 🍩 apple 🍎 banana 🍌 avocado 🥑 bread 🍞 cheese 🧀 egg 🥚 popcorn 🍿 ice_cream 🍨
dog 🐶 cat 🐱 mouse 🐭 rabbit 🐰 fox_face 🦊 bear 🐻 panda_face 🐼 koala 🐨 tiger 🐯 lion 🦁 cow 🐮 pig 🐷
frog 🐸 monkey 🐒 chicken 🐔 penguin 🐧 bird 🐦 eagle 🦅 owl 🦉 unicorn 🦄 bee 🐝 bug 🐛 butterfly 🦋 snail 🐌
turtle 🐢 snake 🐍 octopus 🐙 fish 🐟 whale 🐳 dolphin 🐬 shark 🦈 crab 🦀 sloth 🦥 t_rex 🦖
seedling 🌱 evergreen_tree 🌲 deciduous_tree 🌳 palm_tree 🌴 cactus 🌵 four_leaf_clover 🍀 maple_leaf 🍁
fallen_leaf 🍂 rose 🌹 tulip 🌷 sunflower 🌻 cherry_blossom 🌸 bouquet 💐 mushroom 🍄
rocket 🚀 airplane ✈️ car 🚗 taxi 🚕 bus 🚌 train 🚆 ship 🚢 house 🏠 office 🏢 hospital 🏥 bank 🏦
construction 🚧 rotating_light 🚨 vertical_traffic_light 🚦 fuel_pump ⛽ battery 🔋 electric_plug 🔌
computer 💻 desktop_computer 🖥️ keyboard ⌨️ iphone 📱 phone ☎️ camera 📷 tv 📺 bulb 💡 flashlight 🔦 gear ⚙️
wrench 🔧 hammer 🔨 hammer_and_wrench 🛠️ nut_and_bolt 🔩 toolbox 🧰 link 🔗 paperclip 📎 pushpin 📌 round_pushpin 📍
scissors ✂️ lock 🔒 unlock 🔓 key 🔑 shield 🛡️ mag 🔍 bell 🔔 no_bell 🔕 loudspeaker 📢 mega 📣 microphone 🎤
headphones 🎧 musical_note 🎵 notes 🎶 books 📚 book 📖 notebook 📓 memo 📝 pencil2 ✏️ pen 🖊️ clipboard 📋
calendar 📅 date 📅 spiral_calendar 🗓️ card_index 📇 chart_with_upwards_trend 📈 chart_with_downwards_trend 📉
bar_chart 📊 file_folder 📁 open_file_folder 📂 package 📦 inbox_tray 📥 outbox_tray 📤 email 📧 envelope ✉️
mailbox 📫 moneybag 💰 dollar 💵 euro 💶 credit_card 💳 gem 💎 receipt 🧾 hourglass ⌛ hourglass_flowing_sand ⏳
alarm_clock ⏰ stopwatch ⏱️ timer_clock ⏲️ watch ⌚ crystal_ball 🔮 magic_wand 🪄 test_tube 🧪 dna 🧬 microscope 🔬
telescope 🔭 satellite 📡 pill 💊 syringe 💉 thermometer 🌡️ broom 🧹 basket 🧺 shopping_cart 🛒 bed 🛏️ door 🚪
white_check_mark ✅ heavy_check_mark ✔️ ballot_box_with_check ☑️ x ❌ negative_squared_cross_mark ❎ warning ⚠️
no_entry ⛔ no_entry_sign 🚫 exclamation ❗ question ❓ grey_question ❔ bangbang ‼️ interrobang ⁉️ heavy_plus_sign ➕
heavy_minus_sign ➖ arrow_right ➡️ arrow_left ⬅️ arrow_up ⬆️ arrow_down ⬇️ arrows_counterclockwise 🔄 repeat 🔁
fast_forward ⏩ rewind ⏪ play_or_pause_button ⏯️ pause_button ⏸️ stop_button ⏹️ record_button ⏺️ new 🆕 free 🆓
up 🆙 cool 🆒 ok 🆗 sos 🆘 information_source ℹ️ recycle ♻️ checkered_flag 🏁 triangular_flag_on_post 🚩
red_circle 🔴 orange_circle 🟠 yellow_circle 🟡 green_circle 🟢 large_blue_circle 🔵 purple_circle 🟣 black_circle ⚫
white_circle ⚪ red_square 🟥 green_square 🟩 large_blue_diamond 🔷 small_orange_diamond 🔸 speech_balloon 💬
thought_balloon 💭 zzz 💤 wave_flag 🏳️ flag_nl 🇳🇱 flag_us 🇺🇸 flag_gb 🇬🇧 flag_ir 🇮🇷 flag_de 🇩🇪 flag_eu 🇪🇺
`;

export type Emoji = { name: string; emoji: string };

export const EMOJI: Emoji[] = (() => {
  const p = LIST.trim().split(/\s+/);
  const out: Emoji[] = [];
  for (let i = 0; i + 1 < p.length; i += 2) out.push({ name: p[i], emoji: p[i + 1] });
  return out;
})();
const BY_NAME = new Map(EMOJI.map((e) => [e.name, e.emoji]));

/** The emoji for a shortcode (without colons), or undefined. */
export const emojiFor = (name: string) => BY_NAME.get(name.toLowerCase());

/** Inside inline or fenced code: an odd number of backticks before `at`. */
const inCode = (text: string, at: number) => (text.slice(0, at).match(/`/g)?.length ?? 0) % 2 === 1;

const NAME = '[a-z0-9_+-]';

/**
 * The shortcode being typed at the caret: `:` at the start or after a space or `(`, then 2+
 * name characters with at least one letter, up to the caret. Null in times (10:30), links
 * (https://, the colon follows a letter) and code.
 */
export function emojiQuery(text: string, caret: number): { start: number; q: string } | null {
  const m = new RegExp(`(^|[\\s(]):(${NAME}{2,})$`, 'i').exec(text.slice(0, caret));
  if (!m || !/[a-z]/i.test(m[2])) return null;
  const start = m.index + m[1].length;
  if (inCode(text, start)) return null;
  return { start, q: m[2].toLowerCase() };
}

/** Up to `limit` emoji for a query: the exact name, names starting with it, then names containing it. */
export function searchEmoji(q: string, limit = 8): Emoji[] {
  q = q.toLowerCase();
  const head = EMOJI.filter((e) => e.name.startsWith(q)).sort((a, b) => Number(b.name === q) - Number(a.name === q));
  const rest = EMOJI.filter((e) => !e.name.startsWith(q) && e.name.includes(q));
  const seen = new Set<string>();
  // one row per emoji (thumbsup and +1 are the same)
  return [...head, ...rest].filter((e) => !seen.has(e.emoji) && seen.add(e.emoji)).slice(0, limit);
}

/** Put `emoji` in place of the shortcode from `start` to the caret, plus a space; the new text and caret. */
export function insertEmoji(text: string, start: number, caret: number, emoji: string) {
  const before = text.slice(0, start) + emoji + ' ';
  const after = text.slice(caret);
  return { text: before + (after.startsWith(' ') ? after.slice(1) : after), caret: before.length };
}

/** A full `:name:` just typed before the caret becomes its emoji; null when there is none. */
export function completeShortcode(text: string, caret: number): { text: string; caret: number } | null {
  const m = new RegExp(`(^|[\\s(]):(${NAME}+):$`, 'i').exec(text.slice(0, caret));
  if (!m) return null;
  const emoji = emojiFor(m[2]);
  const start = m.index + m[1].length;
  if (!emoji || inCode(text, start)) return null;
  const before = text.slice(0, start) + emoji;
  return { text: before + text.slice(caret), caret: before.length };
}
