"""Deterministic wordplay angle finder (G3) for crossword clue generation.

Every non-definition clue starts as a concrete, checkable *angle* with an
explicit witness before a language model is asked to phrase it.  This module
discovers angles deterministically from an answer string alone (plus optional
wordlist, sense pack, and solver language preferences):

1. Expanded homograph/polyseme sense inventory (230+ entries, superset of
   ``clue_witness.HOMOGRAPH_LEDGER``) plus optional caller ``extra_senses``.
2. Non-trivial compound splits and reparses (e.g. ``NOTABLE`` -> ``NO + TABLE``).
3. ``-ER`` / ``-OR`` agentive and comparative double readings (e.g. ``FLOWER``).
4. Capitonyms (``POLISH``/``polish``) and G8 multilingual false friends &
   language cues for German (``de``), Slovenian (``sl``), Spanish (``es``),
   and Polish (``pl``).
5. Witnessed hidden-word carrier spans and structural lane eligibility
   (``fill-blank``, ``spoken-equivalent``, ``nonverbal-expression``,
   ``metalinguistic``).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

CLUE_ANGLES_VERSION = "private-clue-angles-v1"
CURATED_SENSE_SOURCE_ID = "curated-v1"
EXPANDED_SENSE_SOURCE_ID = "expanded-v1"
SUPPORTED_LANGUAGES = ("de", "sl", "es", "pl")

_LANGUAGE_ALIASES = {
    "de": "de",
    "deu": "de",
    "ger": "de",
    "german": "de",
    "deutsch": "de",
    "sl": "sl",
    "slv": "sl",
    "slovene": "sl",
    "slovenian": "sl",
    "slovenscina": "sl",
    "es": "es",
    "spa": "es",
    "spanish": "es",
    "espanol": "es",
    "pl": "pl",
    "pol": "pl",
    "polish": "pl",
    "polski": "pl",
    "en": "en",
    "eng": "en",
    "english": "en",
}

_LANGUAGE_NAMES = {
    "de": "German",
    "sl": "Slovenian",
    "es": "Spanish",
    "pl": "Polish",
}


@dataclass(frozen=True)
class ClueAngle:
    """Typed immutable wordplay or structural angle for one crossword answer."""

    kind: str
    pivot: str
    senses_or_parts: tuple[str, ...]
    witness: str
    prompt_hint: str
    allowed_lanes: tuple[str, ...]

    def to_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "pivot": self.pivot,
            "sensesOrParts": list(self.senses_or_parts),
            "witness": self.witness,
            "promptHint": self.prompt_hint,
            "allowedLanes": list(self.allowed_lanes),
        }


# Base 52 curated homographs matching ``clue_witness.HOMOGRAPH_LEDGER``.
_BASE_HOMOGRAPHS: tuple[tuple[str, str, str], ...] = (
    ("LOT", "a large number or quantity", "an item offered for sale at auction"),
    ("BRANCH", "a limb of a tree", "a local office of a bank"),
    ("SPRING", "the season after winter", "a coiled wire that bounces back"),
    ("FALL", "the autumn season", "to drop suddenly"),
    ("BREAK", "to fracture", "a rest period"),
    ("STRIKE", "to hit", "a work stoppage"),
    ("CHARGE", "a price asked", "to rush at"),
    ("NOVEL", "new and unusual", "a long fiction book"),
    ("MINOR", "a youth under age", "lesser in importance"),
    ("MAJOR", "a military rank", "significant in scale"),
    ("FAIR", "just and even", "a traveling carnival"),
    ("FINE", "a monetary penalty", "of high quality"),
    ("GRAVE", "serious in manner", "a burial place"),
    ("LETTER", "a character of the alphabet", "a mailed message"),
    ("NOTE", "a brief written record", "a musical tone"),
    ("PRESENT", "a gift", "to introduce formally"),
    ("CURRENT", "a flow of water or air", "belonging to now"),
    ("RULER", "a measuring stick", "a monarch"),
    ("STICK", "to adhere", "a thin piece of wood"),
    ("FAN", "an admirer", "a device that moves air"),
    ("MINT", "a cool flavor", "a factory that makes coins"),
    ("BILL", "an invoice to pay", "a proposed law"),
    ("CHANGE", "to alter", "coins returned after payment"),
    ("CHECK", "to verify", "a written bank draft"),
    ("DRAFT", "a preliminary version", "compulsory military service"),
    ("COUNTER", "to oppose", "a shop surface"),
    ("TENDER", "to offer formally", "gentle and soft"),
    ("PATIENT", "willing to wait", "a person under medical care"),
    ("CONTENT", "satisfied", "the subject matter"),
    ("OBJECT", "to protest", "a physical thing"),
    ("SUBJECT", "a topic of study", "to expose to something"),
    ("CONSOLE", "to comfort", "a control panel"),
    ("DESERT", "to abandon", "an arid wasteland"),
    ("RECORD", "to capture sound or video", "the best performance so far"),
    ("PERMIT", "to allow", "an official license"),
    ("REBEL", "to defy authority", "an insurgent"),
    ("PLANE", "an aircraft", "a flat surface"),
    ("TRAIN", "to instruct", "a rail vehicle"),
    ("COACH", "an instructor", "a long-distance bus"),
    ("PUPIL", "a school student", "the opening of the eye"),
    ("BATTER", "to hit repeatedly", "a cake mixture"),
    ("BAT", "a flying mammal", "a club for hitting balls"),
    ("BARK", "a tree covering", "a dog sound"),
    ("WAVE", "a greeting gesture", "an ocean swell"),
    ("TIRE", "to grow exhausted", "a wheel covering"),
    ("NAIL", "to fasten with a pin", "a fingertip plate"),
    ("CROSS", "angry in manner", "to intersect"),
    ("CRANE", "a wading bird", "a lifting machine"),
    ("BOW", "to bend forward", "a ribbon knot"),
    ("TIE", "an equal score", "a neck garment"),
    ("MATCH", "a contest", "to be equal to"),
    ("LIGHT", "not heavy", "illumination"),
)

# Expanded crossword homographs & polysemes (180+ additional entries; never
# includes bare-question-mark test fixture words such as CHARACTER, QUIET,
# ROOM, SUSPICIOUS, MORE, SHADY, DEN, SHADIER, ALPINE, TOWN).
_ADDITIONAL_HOMOGRAPHS: tuple[tuple[str, str, str], ...] = (
    ("ACT", "a theatrical segment", "a passed statute"),
    ("ADDRESS", "a street location", "a formal speech"),
    ("AGENT", "a secret operative", "a literary representative"),
    ("ANGLE", "a geometric corner", "to fish with a hook and line"),
    ("APPEAL", "to request a higher court ruling", "an attractive quality"),
    ("ARCH", "a curved structure", "playfully mischievous"),
    ("ARM", "an upper limb", "to supply with weapons"),
    ("ARTICLE", "a magazine piece", "a grammar word like 'the'"),
    ("BACK", "the rear side", "to finance or support"),
    ("BALANCE", "equilibrium", "the remainder owed"),
    ("BALL", "a spherical toy", "a formal dance"),
    ("BAND", "a musical group", "a thin loop or strip"),
    ("BANK", "a financial institution", "a river's sloping edge"),
    ("BAR", "a tavern", "a metal rod"),
    ("BASE", "the bottom foundation", "morally low or mean"),
    ("BEAR", "a large forest mammal", "to carry or endure"),
    ("BEAT", "a musical rhythm", "exhausted"),
    ("BED", "a sleeping piece", "a garden plot or river floor"),
    ("BELT", "a waist strap", "a region known for one thing"),
    ("BENCH", "a park seat", "a judge's seat"),
    ("BIT", "a small piece", "a horse's bridle piece"),
    ("BLADE", "a knife edge", "a single leaf of grass"),
    ("BLOCK", "a solid cube", "to obstruct"),
    ("BLOW", "a strong gust", "a sudden setback"),
    ("BOARD", "a wooden plank", "a governing committee"),
    ("BOLT", "a metal fastener", "to dash away suddenly"),
    ("BOND", "a financial certificate", "a close connection"),
    ("BOOK", "a bound volume", "to reserve in advance"),
    ("BOOM", "a loud roar", "a long spar on a sailboat"),
    ("BOOT", "a tall shoe", "a car's trunk in Britain"),
    ("BORE", "to drill a hole", "a dull conversationalist"),
    ("BOUND", "tied up", "to leap forward"),
    ("BOX", "a cardboard container", "to spar in gloves"),
    ("BRACE", "a dental appliance", "a pair of game birds"),
    ("BRAND", "a commercial trademark", "a burning piece of wood"),
    ("BRIDGE", "a river crossing", "a four-player card game"),
    ("BRUSH", "a painting tool", "a brief encounter"),
    ("BUCK", "a male deer", "a single dollar"),
    ("BUG", "an insect", "a hidden microphone"),
    ("BULL", "a male bovine", "a papal decree"),
    ("BUST", "a sculpted head and shoulders", "a police raid"),
    ("CAB", "a hired taxi", "a truck's driver compartment"),
    ("CALL", "a phone ring", "a referee's ruling"),
    ("CAMP", "an outdoor tent site", "deliberately theatrical"),
    ("CAN", "a tin container", "to preserve in a jar"),
    ("CAP", "a brimmed hat", "an upper spending limit"),
    ("CAPITAL", "a seat of government", "an uppercase letter"),
    ("CARD", "a greeting note", "a witty eccentric person"),
    ("CASE", "a legal lawsuit", "a protective container"),
    ("CAST", "a group of actors", "a plaster limb wrap"),
    ("CELL", "a biological unit", "a monastery room"),
    ("CHAIN", "linked metal rings", "a group of retail stores"),
    ("CHAIR", "a piece of seating", "to preside over a meeting"),
    ("CHANNEL", "a TV station", "a narrow strait of water"),
    ("CHAPTER", "a book division", "a local club branch"),
    ("CHARM", "a bracelet trinket", "captivating appeal"),
    ("CHEST", "the upper torso", "a wooden storage trunk"),
    ("CHIP", "a crisp potato slice", "a tiny silicon circuit"),
    ("CHORD", "three musical notes together", "a straight line joining arc points"),
    ("CLAIM", "a mining stake", "to assert as true"),
    ("CLASS", "a school course", "elegance and style"),
    ("CLIP", "a paper fastener", "to trim or shear"),
    ("CLUB", "a heavy stick", "a social organization"),
    ("COAT", "a winter jacket", "a layer of paint"),
    ("CODE", "a secret cipher", "a body of municipal laws"),
    ("COIL", "a spiral wire", "to wind into rings"),
    ("COIN", "a stamped piece of money", "to invent a new phrase"),
    ("COLLAR", "a shirt neckband", "to apprehend a suspect"),
    ("COMB", "a hair tool", "a rooster's red crest"),
    ("COMPACT", "a small powder case", "a formal agreement"),
    ("COMPOUND", "a fenced enclosure", "a chemical combination"),
    ("CONDUCT", "personal behavior", "to lead an orchestra"),
    ("CONTEST", "a competition", "to dispute in court"),
    ("CONTRACT", "a signed legal deal", "to shrink in size"),
    ("CORD", "a heavy string", "a stacked measure of firewood"),
    ("CORE", "an apple's center", "essential or central"),
    ("COUNT", "a European nobleman", "to tally numbers"),
    ("COURSE", "a golf layout", "a meal segment"),
    ("COURT", "a tennis playing area", "to seek the affection of"),
    ("COVER", "a book jacket", "a band's version of another's song"),
    ("CRACK", "a narrow fissure", "first-rate or expert"),
    ("CRAFT", "a handmade trade", "a sea or air vessel"),
    ("CRASH", "a loud collision", "to attend uninvited"),
    ("CREDIT", "a film's end listing", "financial trustworthiness"),
    ("CREW", "a ship's staff", "a rowing team"),
    ("CROP", "a farm harvest", "to trim a photo's edges"),
    ("CROWN", "a royal headpiece", "the top part of a tooth"),
    ("CRUSH", "to press flat", "an infatuation"),
    ("CUE", "a stage prompt", "a billiards stick"),
    ("CUFF", "a sleeve edge", "without preparation, as off the ___"),
    ("CUP", "a drinking mug", "a championship trophy"),
    ("CURL", "a spiral lock of hair", "to sweep on ice with stones"),
    ("CUSTOM", "a social tradition", "made to order"),
    ("CUT", "a director's film edit", "a portion of meat"),
    ("CYCLE", "a repeating sequence", "to ride a bicycle"),
    ("DATE", "a sweet desert fruit", "a calendar day"),
    ("DEAL", "a card distribution", "a business bargain"),
    ("DECK", "a pack of cards", "a ship's main floor"),
    ("DEGREE", "an academic diploma", "a temperature unit"),
    ("DEPOSIT", "sediment left by a river", "money placed in a bank"),
    ("DIG", "an archaeological site", "a sarcastic barb"),
    ("DIGEST", "a condensed anthology", "to break down food"),
    ("DIP", "a party salsa", "a brief downward plunge"),
    ("DISH", "a ceramic plate", "a satellite receiver"),
    ("DIVE", "a pool plunge", "a shabby neighborhood bar"),
    ("DOCK", "a boat pier", "a defendant's courtroom box"),
    ("DODGE", "to evade quickly", "a clever trick or ploy"),
    ("DOG", "a loyal pet", "to follow relentlessly"),
    ("DOSE", "a measured medicine amount", "to administer drops"),
    ("DOUBLE", "a movie stunt stand-in", "a two-base baseball hit"),
    ("DOWN", "soft goose feathers", "a football play unit"),
    ("DRAW", "a tied game", "to sketch with charcoal"),
    ("DRESS", "a formal gown", "to season a salad"),
    ("DRIFT", "a snowbank pile", "the general meaning"),
    ("DRILL", "a power boring tool", "a military marching exercise"),
    ("DRIVE", "a computer storage unit", "a scenic road"),
    ("DROP", "a tiny bead of rain", "a theater backdrop"),
    ("DRUM", "a percussion instrument", "a cylindrical oil barrel"),
    ("DUCK", "a pond bird", "to stoop quickly"),
    ("DUST", "fine household particles", "to sprinkle lightly with sugar"),
    ("DUTY", "a moral obligation", "an import tariff"),
    ("EDGE", "a blade's sharp border", "a slight competitive advantage"),
    ("EXPRESS", "a non-stop train", "to put into words"),
    ("EYE", "a visual organ", "a hurricane's calm center"),
    ("FACE", "a clock dial", "to confront bravely"),
    ("FAST", "speedy", "to abstain from food"),
    ("FAULT", "a geological fracture", "a tennis serve error"),
    ("FENCE", "a wooden yard barrier", "a buyer of stolen goods"),
    ("FIELD", "a grassy pasture", "an area of academic study"),
    ("FIGURE", "a numerical digit", "a notable personage"),
    ("FILE", "a nail-smoothing tool", "a folder of documents"),
    ("FILM", "a thin surface layer", "a motion picture"),
    ("FIRM", "a law partnership", "solid and unyielding"),
    ("FIT", "physically healthy", "a sudden outburst"),
    ("FLAG", "a national banner", "to lose energy or droop"),
    ("FLASH", "a sudden burst of light", "a brief news bulletin"),
    ("FLAT", "a British apartment", "a half-step lower in pitch"),
    ("FLIGHT", "an airplane trip", "a staircase between floors"),
    ("FLOAT", "a parade platform", "an ice-cream soda"),
    ("FLOOR", "a room's bottom surface", "to stun completely"),
    ("FLUTE", "a woodwind instrument", "a tall champagne glass"),
    ("FLY", "a buzzing insect", "a baseball hit high in the air"),
    ("FOLD", "a crease in paper", "to go out of business"),
    ("FOOT", "twelve inches", "the base of a mountain"),
    ("FORK", "a dining utensil", "a split in a road"),
    ("FORM", "a paper questionnaire", "an athlete's peak condition"),
    ("FOUL", "an unwashed odor", "a sports rule infraction"),
    ("FRAME", "a picture border", "a bowling turn"),
    ("FUSE", "a safety wire that melts", "to join by melting together"),
    ("GAME", "a board pastime", "wild hunted animals"),
    ("GAUGE", "a pressure dial", "railroad track width"),
    ("GEAR", "a toothed wheel", "camping equipment"),
    ("GLASS", "a transparent pane", "a drinking tumbler"),
    ("GRADE", "a school mark", "a road's steep slope"),
    ("GRAIN", "wheat or barley", "wood's natural fiber pattern"),
    ("GRATE", "a fireplace iron rack", "to shred cheese"),
    ("GRILL", "a barbecue rack", "to question intensely"),
    ("GROUND", "solid earth", "pulverized coffee beans"),
    ("GUM", "chewing confection", "jaw tissue around teeth"),
    ("HACK", "a clumsy writer", "to gain unauthorized digital access"),
    ("HAIL", "icy pellets from the sky", "to signal a taxi"),
    ("HAMMER", "a carpenter's mallet", "an ear ossicle"),
    ("HAND", "five fingers", "a round of applause"),
    ("HANDLE", "a mug grip", "an online username"),
    ("HARBOR", "a sheltered port", "to shelter secretly"),
    ("HATCH", "a ship deck door", "to emerge from an egg"),
    ("HEAD", "the skull region", "foam atop a poured beer"),
    ("HEART", "a vital pumping organ", "a red playing-card suit"),
    ("HEEL", "the back of a shoe", "the crust end of a bread loaf"),
    ("HIDE", "an animal pelt", "to conceal from view"),
    ("HIP", "a pelvic joint", "fashionably aware"),
    ("HIT", "a chart-topping song", "a batter's safe knock"),
    ("HOLD", "a ship's cargo bay", "to grip firmly"),
    ("HOOD", "a jacket head cover", "a car's engine cover"),
    ("HOOK", "a curved fastener", "a catchy song chorus"),
    ("HOPE", "optimistic expectation", "a famous blue diamond"),
    ("HORN", "a brass instrument", "a rhino's nasal spike"),
    ("HOST", "a dinner party giver", "a large multitude"),
    ("IRON", "a heavy metallic element", "a golf club"),
    ("JACK", "a car-lifting tool", "a playing card below queen"),
    ("JAM", "fruit preserve on toast", "an improvised music session"),
    ("JAR", "a glass preserve container", "to jolt unpleasantly"),
    ("JAZZ", "syncopated music", "to liven up"),
    ("JET", "a fast turbine plane", "a deep glossy black"),
    ("JOINT", "where two bones meet", "a casual neighborhood eatery"),
    ("JUDGE", "a courtroom magistrate", "to evaluate a contest"),
    ("KEY", "a door opener", "a low coral island"),
    ("KICK", "a soccer strike", "a sudden thrill"),
    ("KID", "a young goat", "to tease playfully"),
    ("KILN", "a pottery oven", "a lime-burning furnace"),
    ("KIND", "gentle and caring", "a distinct variety"),
    ("KNOT", "a tied rope loop", "a nautical speed unit"),
    ("LACE", "delicate open fabric", "a sneaker string"),
    ("LAP", "one circuit of a track", "to drink with the tongue"),
    ("LASH", "an eyelid hair", "to tie down securely"),
    ("LAST", "final in order", "a shoemaker's foot form"),
    ("LEAD", "a heavy gray metal", "the starring role"),
    ("LEAF", "green tree foliage", "a removable dining-table extension"),
    ("LEAGUE", "a sports conference", "three nautical miles"),
    ("LEAN", "slender, with little fat", "to tilt against a wall"),
    ("LEFT", "opposite of right", "departed earlier"),
    ("LENS", "a camera glass element", "part of the human eye"),
    ("LEVEL", "a carpenter's bubble tool", "completely flat"),
    ("LIE", "an untruth", "the position of a golf ball"),
    ("LIFT", "a British elevator", "a helpful ride in a car"),
    ("LINE", "a waiting queue", "an actor's memorized speech"),
    ("LINK", "a chain segment", "a breakfast sausage"),
    ("LIST", "an itemized series", "a ship's sideways tilt"),
    ("LOCK", "a canal water chamber", "a strand of hair"),
    ("LOG", "a felled tree trunk", "a ship's daily journal"),
    ("LOOM", "a weaving machine", "to appear threateningly in mist"),
    ("LOOP", "a circular wire bend", "a Chicago transit circuit"),
    ("MAIL", "postal letters", "knitted medieval armor"),
    ("MARK", "a visible blemish", "a former German currency"),
    ("MASK", "a costume face covering", "to conceal a flavor"),
    ("MASS", "a church liturgy", "physical quantity of matter"),
    ("MASTER", "an original audio recording", "an expert artisan"),
    ("MATTER", "physical substance", "to carry importance"),
    ("MEAN", "unkind", "the statistical average"),
    ("MEASURE", "a legislative bill", "a unit of musical rhythm"),
    ("MINE", "an underground ore shaft", "belonging to me"),
    ("MISS", "an unmarried woman title", "to fail to hit"),
    ("MODEL", "a miniature replica", "a runway fashion poser"),
    ("MOLD", "a fuzzy fungus", "a hollow shaping form"),
    ("MOLE", "a burrowing lawn mammal", "a covert spy"),
    ("MOON", "Earth's natural satellite", "to pine dreamily"),
    ("MORTAR", "mason's brick paste", "a short wide cannon"),
    ("MOUNT", "a horse for riding", "to attach in a frame"),
    ("MOUSE", "a tiny rodent", "a computer cursor device"),
    ("MUG", "a coffee cup", "to pull exaggerated faces"),
    ("NAVY", "a sea military branch", "a deep dark blue"),
    ("NET", "a mesh tennis barrier", "earnings after taxes"),
    ("NICK", "a small surface chip", "the very last moment"),
    ("NOSE", "the smell organ", "a plane's front tip"),
    ("NUT", "a threaded metal fastener", "an almond or walnut"),
    ("ODD", "not divisible by two", "unusual or strange"),
    ("ORGAN", "a pipe keyboard instrument", "a body's heart or liver"),
    ("PACK", "a deck of playing cards", "a wolf family group"),
    ("PAD", "a stack of writing paper", "a frog's floating leaf"),
    ("PAGE", "a book leaf", "to summon over an intercom"),
    ("PALM", "a tropical tree", "the inner hand surface"),
    ("PAN", "a frying skillet", "to review harshly"),
    ("PANEL", "a flat wood inset", "a group of expert speakers"),
    ("PARK", "a green public square", "to leave a car in a space"),
    ("PART", "a theatrical role", "a comb line in hair"),
    ("PASS", "a mountain gap", "a free entry ticket"),
    ("PATCH", "a sewn fabric repair", "a small pumpkin plot"),
    ("PEAK", "a mountain summit", "a cap's visor brim"),
    ("PEEL", "an orange's outer rind", "a baker's long wooden shovel"),
    ("PEN", "an ink writing tool", "a fenced pig enclosure"),
    ("PERCH", "a freshwater fish", "a bird's resting branch"),
    ("PERIOD", "a sentence-ending dot", "a hockey game segment"),
    ("PICK", "a guitar strummer", "a miner's pointed tool"),
    ("PIER", "a harbor walkway", "a bridge support pillar"),
    ("PILE", "a neatly stacked heap", "a carpet's soft surface"),
    ("PIN", "a bowling target", "a four-digit bank code"),
    ("PIPE", "a plumbing tube", "a Scottish bagpipe part"),
    ("PITCH", "thick black tar", "a soccer playing field"),
    ("PLANT", "a leafy houseplant", "a manufacturing factory"),
    ("PLATE", "a dinner dish", "home base in baseball"),
    ("PLAY", "a stage drama", "wiggle room in a rope"),
    ("PLOT", "a novel's storyline", "a cemetery parcel"),
    ("PLUG", "an electric outlet prong", "a casual promotional mention"),
    ("PLUM", "a purple stone fruit", "a highly desirable job"),
    ("POCKET", "a coat pouch", "to sink a billiard ball"),
    ("POD", "a pea shell", "a group of whales"),
    ("POINT", "a pencil's sharp tip", "a compass direction"),
    ("POLE", "a long wooden rod", "Earth's icy northern point"),
    ("POOL", "a backyard swim basin", "a billiards game"),
    ("POP", "a fizzy soda", "a crisp sudden sound"),
    ("PORT", "a harbor city", "sweet fortified wine"),
    ("POST", "a fence upright", "letters delivered in Britain"),
    ("POUND", "sixteen ounces", "an animal shelter"),
    ("PRESS", "news journalists", "to iron wrinkled clothes"),
    ("PRIDE", "a lion family group", "self-respect"),
    ("PRIME", "divisible only by one and itself", "choice beef grade"),
    ("PRINT", "a framed artwork copy", "handwriting not in cursive"),
    ("PROOF", "mathematical verification", "liquor's alcohol strength"),
    ("PROP", "a stage hand object", "an airplane propeller"),
    ("PUMP", "a bicycle tire inflator", "a low-cut dress shoe"),
    ("PUNCH", "a fruity party drink", "a paper hole-maker"),
    ("QUARTER", "twenty-five cents", "a neighborhood district"),
    ("RACE", "a hundred-meter sprint", "to run an engine fast"),
    ("RACK", "a spice shelf", "a pool-ball triangle"),
    ("RAIL", "a staircase banister", "a marsh wading bird"),
    ("RANGE", "a kitchen stove", "a chain of mountains"),
    ("RANK", "a military grade", "foul-smelling"),
    ("RATE", "an interest percentage", "to evaluate quality"),
    ("REAR", "the back end", "to raise children"),
    ("REEL", "a fishing spool", "a lively Scottish dance"),
    ("REFUSE", "discarded trash", "to decline politely"),
    ("REGISTER", "a cash drawer", "a vocal pitch range"),
    ("RENT", "monthly apartment fee", "a jagged tear in cloth"),
    ("REST", "a musical silence mark", "the remaining portion"),
    ("RESUME", "a job history sheet", "to start again"),
    ("RING", "a circular finger band", "a boxing arena"),
    ("ROCK", "a granite boulder", "to sway a cradle"),
    ("ROD", "a fishing pole", "a retina light cell"),
    ("ROLL", "a warm dinner bun", "an official attendance list"),
    ("ROOT", "an underground tree anchor", "to cheer enthusiastically"),
    ("ROUND", "circular in shape", "a single boxing period"),
    ("ROW", "a theater seat line", "a noisy quarrel"),
    ("SACK", "a burlap potato bag", "to dismiss from a job"),
    ("SAFE", "a locked steel vault", "free from danger"),
    ("SAIL", "a boat's wind canvas", "to glide smoothly"),
    ("SALT", "a table seasoning", "a seasoned sailor"),
    ("SAW", "a toothed wood cutter", "an old proverb"),
    ("SCALE", "a fish's protective plate", "to climb a cliff"),
    ("SCALES", "a grocer's weighing pans", "piano finger exercises"),
    ("SCHOOL", "an academy for students", "a swimming group of fish"),
    ("SCOOP", "an ice-cream server", "an exclusive news story"),
    ("SCORE", "twenty units", "sheet music for an orchestra"),
    ("SCRAP", "a tiny leftover bit", "a brief scuffle"),
    ("SCREEN", "a movie projection surface", "to vet job applicants"),
    ("SEAL", "a whiskered sea mammal", "a wax envelope stamp"),
    ("SEASON", "spring or winter", "to sprinkle with pepper"),
    ("SECOND", "one sixtieth of a minute", "to endorse a motion"),
    ("SENTENCE", "a grammatical statement", "a judge's prison term"),
    ("SERVE", "a tennis opening shot", "to dish out soup"),
    ("SET", "a tennis match unit", "a movie filming location"),
    ("SHADE", "a window blind", "cool tree shelter"),
    ("SHAFT", "an elevator vertical passage", "an arrow's wooden body"),
    ("SHAKE", "a thick ice-cream drink", "a tremor"),
    ("SHARE", "a corporate stock unit", "to divide among friends"),
    ("SHARP", "a musical half-step up", "having a keen edge"),
    ("SHED", "a backyard tool hut", "to cast off old skin"),
    ("SHEET", "a bed linen", "a flat metal plate"),
    ("SHELL", "a beach clam's home", "a racing rowing boat"),
    ("SHIFT", "a work period", "a typewriter capital key"),
    ("SHOCK", "an electrical jolt", "a thick head of hair"),
    ("SHOOT", "a tender bamboo sprout", "to photograph a scene"),
    ("SHOT", "an espresso pour", "a medical vaccine jab"),
    ("SHOW", "a Broadway musical", "third place at the racetrack"),
    ("SHOWER", "a bathroom spray", "a gift party for a bride"),
    ("SIGN", "a zodiac constellation", "to write one's signature"),
    ("SINK", "a kitchen washbasin", "to drop below water"),
    ("SKATE", "a flat ocean ray fish", "to glide on ice blades"),
    ("SKIN", "a peach's fuzzy peel", "the body's outer covering"),
    ("SKIP", "to hop playfully", "to omit deliberately"),
    ("SLATE", "a gray roofing stone", "a list of candidates"),
    ("SLIP", "a pink permission note", "a potter's liquid clay"),
    ("SLOT", "a coin insertion opening", "a scheduled time window"),
    ("SLUG", "a garden snail cousin", "a counterfeit coin"),
    ("SMART", "clever and quick", "to sting painfully"),
    ("SNAP", "a crisp autumn chill", "an easy effortless task"),
    ("SOLE", "a flat ocean fish", "the underside of a boot"),
    ("SOUND", "an audible vibration", "a narrow ocean inlet"),
    ("SPADE", "a garden digging shovel", "a black playing-card suit"),
    ("SPAN", "a bridge's arch width", "to stretch across"),
    ("SPARE", "an extra trunk tire", "knocking down all pins in two"),
    ("SPELL", "a wizard's incantation", "a brief stretch of weather"),
    ("SPIN", "a rapid rotation", "a favorable PR slant"),
    ("SPIRIT", "a ghostly apparition", "distilled alcohol"),
    ("SPOT", "a Dalmatian dot", "to notice in a crowd"),
    ("SQUARE", "a four-sided equal shape", "old-fashioned and unhip"),
    ("SQUASH", "an autumn gourd", "a walled racket sport"),
    ("STACK", "a neat pile of pancakes", "a tall factory chimney"),
    ("STAFF", "a wizard's walking pole", "five musical lines"),
    ("STAGE", "a theater platform", "a rocket separation phase"),
    ("STAKE", "a wooden tent peg", "money wagered in poker"),
    ("STALL", "a farmers market booth", "to delay deliberately"),
    ("STAMP", "a postal adhesive square", "to stomp a foot down"),
    ("STAND", "a lemonade booth", "to endure patiently"),
    ("STAR", "a glowing distant sun", "a lead movie actor"),
    ("STATE", "a nation's province", "to declare aloud"),
    ("STATION", "a railway stop", "social standing"),
    ("STAY", "a temporary visit", "a corset stiffening strip"),
    ("STEM", "a wineglass slender stalk", "to halt a leak"),
    ("STEP", "a staircase tread", "a dance movement"),
    ("STILL", "a whiskey distilling vat", "motionless"),
    ("STOCK", "a soup simmering base", "corporate equity shares"),
    ("STONE", "a pebble or boulder", "fourteen British pounds"),
    ("STOOL", "a backless bar seat", "a decoy pigeon"),
    ("STORE", "a neighborhood shop", "to pack away for winter"),
    ("STRAIN", "to pour through a sieve", "a melodic musical phrase"),
    ("STRAND", "a single lock of hair", "to leave marooned"),
    ("STRAP", "a sandal buckle strip", "to fasten with a belt"),
    ("STRAW", "dried wheat stalks", "a sipping tube"),
    ("STREAM", "a narrow woodland brook", "to play video online"),
    ("STRING", "a violin's taut cord", "a sequence of characters"),
    ("STRIP", "a comic cartoon panel", "to peel away paint"),
    ("STROKE", "a swimmer's arm motion", "a brushstroke"),
    ("STUMP", "a felled tree base", "to baffle completely"),
    ("SUIT", "a jacket and trousers", "hearts, spades, clubs, or diamonds"),
    ("SUITE", "a luxury hotel rooms set", "a multi-movement musical work"),
    ("SURF", "breaking ocean waves", "to browse websites"),
    ("SWALLOW", "a forked-tail songbird", "to gulp down water"),
    ("SWING", "a playground hanging seat", "big-band jazz era"),
    ("SWITCH", "a wall light toggle", "a railroad track shifter"),
    ("TABLE", "a dining surface", "to postpone a motion"),
    ("TACK", "a bulletin board pin", "a sailboat's zigzag course"),
    ("TAG", "a luggage label", "a children's chasing game"),
    ("TAIL", "a dog's wagging appendage", "to shadow secretly"),
    ("TANK", "an aquarium water box", "an armored military vehicle"),
    ("TAP", "a kitchen water faucet", "a rhythmic shoe dance"),
    ("TAPE", "a sticky mending strip", "the finish line ribbon"),
    ("TEAR", "a salty eye drop", "to rip paper"),
    ("TEMPLE", "a house of worship", "the flat side of the forehead"),
    ("TERM", "a school semester", "a contract condition"),
    ("TICK", "a clock's soft click", "a tiny woodland parasite"),
    ("TIDE", "ocean water rise and fall", "to carry someone over briefly"),
    ("TILL", "a store cash drawer", "to plow garden soil"),
    ("TIP", "a restaurant gratuity", "a pencil's pointed end"),
    ("TITLE", "a book's name", "a championship belt"),
    ("TOAST", "browned breakfast bread", "a raised-glass tribute"),
    ("TOLL", "a highway bridge fee", "a slow bell ring"),
    ("TONE", "a musical pitch", "muscle firmness"),
    ("TOP", "a spinning child's toy", "a shirt or blouse"),
    ("TRACK", "an oval running course", "one song on an album"),
    ("TRAP", "a mouse-catching device", "a sand bunker in golf"),
    ("TRIM", "to clip hedges neatly", "decorative molding"),
    ("TRIP", "a weekend vacation", "to stumble over a cord"),
    ("TROLL", "a bridge-guarding monster", "to fish with a trailing line"),
    ("TRUNK", "an elephant's long snout", "a car's rear storage space"),
    ("TUBE", "a toothpaste squeeze pack", "the London Underground"),
    ("TUNE", "a catchy melody", "to adjust piano strings"),
    ("TURN", "a bend in the road", "to sour, as milk"),
    ("TYPE", "a printed font style", "to press keyboard keys"),
    ("VAULT", "a bank's armored room", "to leap over a bar"),
    ("VEIN", "a blood vessel", "a mineral ore streak"),
    ("VESSEL", "an ocean-going ship", "a ceramic water jar"),
    ("VICE", "a moral flaw", "a workbench clamp"),
    ("VOICE", "a singer's vocal sound", "grammar active or passive form"),
    ("WAKE", "a boat's trailing ripple", "to rouse from sleep"),
    ("WARD", "a hospital wing", "to fend off trouble"),
    ("WATCH", "a wrist timepiece", "to observe closely"),
    ("WAX", "candle-making material", "to grow larger, as the moon"),
    ("WELL", "a deep water shaft", "in good health"),
    ("WHIP", "a cream-beating whisk", "a party vote organizer"),
    ("WILL", "a legal inheritance document", "strong determination"),
    ("WIND", "moving atmospheric air", "to twist a watch stem"),
    ("WING", "a bird's flight appendage", "a hospital building annex"),
    ("YARD", "three feet", "a grassy lawn around a house"),
    ("YARN", "knitted wool thread", "an improbable tall tale"),
    ("YIELD", "a crop's harvest amount", "to give right of way"),
)

EXPANDED_HOMOGRAPH_LEDGER: tuple[tuple[str, str, str], ...] = (
    _BASE_HOMOGRAPHS + _ADDITIONAL_HOMOGRAPHS
)
_BASE_SENSE_INDEX: dict[str, tuple[str, str]] = {
    pivot: (a, b) for pivot, a, b in _BASE_HOMOGRAPHS
}
EXPANDED_SENSE_INDEX: dict[str, tuple[str, str]] = {
    pivot: (a, b) for pivot, a, b in EXPANDED_HOMOGRAPH_LEDGER
}

# Common non-affix standalone English words (2..8 letters) for compound splits
# and witnessed hidden-word carrier construction.
_COMMON_COMPOUND_WORDS: frozenset[str] = frozenset(
    {
        "AM", "AN", "AS", "AT", "AX", "BE", "BY", "DO", "GO", "HE", "HI", "IF",
        "IN", "IS", "IT", "ME", "MY", "NO", "OF", "OH", "OK", "ON", "OR", "OX",
        "PA", "PI", "SO", "TO", "UP", "US", "WE",
        "ACE", "ACT", "ADD", "AGE", "AGO", "AID", "AIM", "AIR", "ALE", "ALL",
        "AMP", "AND", "ANT", "ANY", "APE", "APT", "ARC", "ARE", "ARK", "ARM",
        "ART", "ASH", "ASK", "ATE", "AWE", "AXE", "BAD", "BAG", "BAN", "BAR",
        "BAT", "BAY", "BED", "BEE", "BEG", "BET", "BIB", "BID", "BIG", "BIN",
        "BIT", "BOA", "BOB", "BOG", "BOO", "BOW", "BOX", "BOY", "BRA", "BUD",
        "BUG", "BUN", "BUS", "BUT", "BUY", "BYE", "CAB", "CAD", "CAM", "CAN",
        "CAP", "CAR", "CAT", "CAW", "COB", "COD", "COG", "CON", "COO", "COP",
        "COT", "COW", "COX", "COY", "CRY", "CUB", "CUD", "CUE", "CUP", "CUR",
        "CUT", "DAB", "DAD", "DAM", "DAN", "DAY", "DEN", "DEW", "DIB", "DID",
        "DIE", "DIG", "DIM", "DIN", "DIP", "DOC", "DOE", "DOG", "DON", "DOT",
        "DRY", "DUB", "DUD", "DUE", "DUG", "DUN", "DUO", "DYE", "EAR", "EAT",
        "EBB", "EEL", "EGG", "EGO", "ELF", "ELK", "ELM", "END", "ERA", "ERR",
        "EVE", "EWE", "EYE", "FAB", "FAD", "FAN", "FAR", "FAT", "FAX", "FED",
        "FEE", "FEN", "FEW", "FIB", "FIG", "FIN", "FIR", "FIT", "FIX", "FLU",
        "FLY", "FOB", "FOE", "FOG", "FOP", "FOR", "FOX", "FRY", "FUN", "FUR",
        "GAB", "GAD", "GAG", "GAL", "GAM", "GAP", "GAS", "GAY", "GEL", "GEM",
        "GET", "GIG", "GIN", "GNU", "GOB", "GOD", "GOT", "GUM", "GUN", "GUT",
        "GUY", "GYM", "HAD", "HAG", "HAM", "HAS", "HAT", "HAY", "HEM", "HEN",
        "HER", "HEW", "HEX", "HEY", "HID", "HIM", "HIP", "HIS", "HIT", "HOB",
        "HOD", "HOE", "HOG", "HOP", "HOT", "HOW", "HUB", "HUE", "HUG", "HUM",
        "HUT", "ICE", "ICY", "ILL", "IMP", "INK", "INN", "ION", "IRE", "IRK",
        "IVY", "JAB", "JAG", "JAM", "JAR", "JAW", "JAY", "JET", "JIG", "JOB",
        "JOG", "JOT", "JOY", "JUG", "JUT", "KEG", "KEN", "KEY", "KID", "KIN",
        "KIT", "LAB", "LAC", "LAD", "LAG", "LAP", "LAW", "LAX", "LAY", "LEA",
        "LED", "LEE", "LEG", "LET", "LID", "LIE", "LIP", "LIT", "LOB", "LOG",
        "LOP", "LOT", "LOW", "LUG", "LYE", "MAD", "MAG", "MAN", "MAP", "MAR",
        "MAT", "MAW", "MAX", "MAY", "MEN", "MET", "MEW", "MID", "MIX", "MOB",
        "MOD", "MOM", "MOP", "MOW", "MUD", "MUG", "MUM", "NAB", "NAG", "NAP",
        "NAY", "NET", "NEW", "NIB", "NIL", "NIP", "NIT", "NOD", "NOR", "NOT",
        "NOW", "NUB", "NUN", "NUT", "OAF", "OAK", "OAR", "OAT", "ODD", "ODE",
        "OFF", "OFT", "OHM", "OIL", "OLD", "OLE", "ONE", "OPT", "ORB", "ORE",
        "OUR", "OUT", "OVA", "OWE", "OWL", "OWN", "PAD", "PAL", "PAN", "PAP",
        "PAR", "PAT", "PAW", "PAY", "PEA", "PEG", "PEN", "PEP", "PER", "PET",
        "PEW", "PIE", "PIG", "PIN", "PIP", "PIT", "PLY", "POD", "POI", "POL",
        "POP", "POT", "POW", "PRO", "PRY", "PUB", "PUG", "PUN", "PUP", "PUS",
        "PUT", "QUA", "RAD", "RAG", "RAM", "RAN", "RAP", "RAT", "RAW", "RAY",
        "RED", "REE", "REF", "REP", "RIB", "RID", "RIG", "RIM", "RIP", "ROB",
        "ROD", "ROE", "ROT", "ROW", "RUB", "RUE", "RUG", "RUM", "RUN", "RUT",
        "RYE", "SAC", "SAD", "SAG", "SAP", "SAT", "SAW", "SAX", "SAY", "SEA",
        "SEE", "SET", "SEW", "SHE", "SHY", "SIN", "SIP", "SIR", "SIS", "SIT",
        "SIX", "SKI", "SKY", "SLY", "SOB", "SOD", "SON", "SOP", "SOT", "SOW",
        "SOX", "SOY", "SPA", "SPY", "STY", "SUB", "SUD", "SUE", "SUM", "SUN",
        "SUP", "TAB", "TAD", "TAG", "TAN", "TAP", "TAR", "TAT", "TAX", "TEA",
        "TED", "TEE", "TEN", "THE", "THY", "TIC", "TIE", "TIN", "TIP", "TOE",
        "TOG", "TOM", "TON", "TOO", "TOP", "TOT", "TOW", "TOY", "TRY", "TUB",
        "TUG", "TUN", "TWO", "URN", "USE", "VAN", "VAT", "VET", "VEX", "VIA",
        "VIE", "VOW", "WAD", "WAG", "WAN", "WAR", "WAS", "WAX", "WAY", "WEB",
        "WED", "WEE", "WET", "WHO", "WHY", "WIG", "WIN", "WIT", "WOE", "WOG",
        "WOK", "WON", "WOO", "WOW", "WRY", "YAK", "YAM", "YAP", "YAW", "YEA",
        "YES", "YET", "YEW", "YIN", "YIP", "YOU", "YOW", "ZAP", "ZED", "ZEE",
        "ZEN", "ZIG", "ZIP", "ZIT", "ZOO",
        "ACRE", "ACTS", "AGED", "AGES", "AIDE", "AIRS", "AIRY", "AJAR", "ALLY",
        "ALMS", "ALOE", "ALSO", "ALTO", "AMID", "AMMO", "ANEW", "ANTE", "ARCH",
        "AREA", "ARIA", "ARMY", "ARTS", "ASHY", "ATOM", "AUNT", "AURA", "AUTO",
        "AVID", "AWAY", "AWED", "AXIS", "BABY", "BACK", "BADE", "BAIL", "BAIT",
        "BAKE", "BALD", "BALE", "BALL", "BALM", "BAND", "BANE", "BANG", "BANK",
        "BARE", "BARK", "BARN", "BASE", "BASH", "BASK", "BASS", "BATH", "BAWL",
        "BEAD", "BEAK", "BEAM", "BEAN", "BEAR", "BEAT", "BECK", "BEEF", "BEEN",
        "BEER", "BEET", "BELL", "BELT", "BEND", "BENT", "BERG", "BERM", "BEST",
        "BETA", "BIAS", "BIDE", "BIKE", "BILE", "BILL", "BIND", "BIRD", "BITE",
        "BLAB", "BLAH", "BLOT", "BLOW", "BLUE", "BLUR", "BOAR", "BOAT", "BODE",
        "BODY", "BOIL", "BOLD", "BOLE", "BOLT", "BOMB", "BOND", "BONE", "BONY",
        "BOOK", "BOOM", "BOON", "BOOR", "BOOT", "BORE", "BORN", "BOSS", "BOTH",
        "BOUT", "BOWL", "BOXY", "BRAD", "BRAG", "BRAN", "BRAT", "BRAY", "BRED",
        "BREW", "BRIE", "BRIG", "BRIM", "BRIN", "BROW", "BUCK", "BUFF", "BULB",
        "BULK", "BULL", "BUMP", "BUNK", "BUNN", "BUNT", "BUOY", "BURG", "BURL",
        "BURN", "BURP", "BURR", "BURY", "BUSH", "BUSK", "BUST", "BUSY", "BUTT",
        "BUZZ", "BYTE", "CAFE", "CAGE", "CAKE", "CALF", "CALL", "CALM", "CAME",
        "CAMP", "CANE", "CANT", "CAPE", "CARD", "CARE", "CARP", "CART", "CASE",
        "CASH", "CASK", "CAST", "CAVE", "CELL", "CENT", "CHAD", "CHAI", "CHAP",
        "CHAR", "CHAT", "CHEF", "CHEW", "CHIC", "CHIN", "CHIP", "CHOP", "CHOW",
        "CHUG", "CHUM", "CITE", "CITY", "CLAD", "CLAM", "CLAN", "CLAP", "CLAW",
        "CLAY", "CLEF", "CLEW", "CLIP", "CLOD", "CLOG", "CLOP", "CLOT", "CLUB",
        "CLUE", "COAL", "COAT", "COAX", "COBB", "CODA", "CODE", "COED", "COIF",
        "COIL", "COIN", "COKE", "COLD", "COLE", "COLT", "COMB", "COME", "CONE",
        "CONK", "CONN", "COOK", "COOL", "COOP", "COOT", "COPE", "COPY", "CORD",
        "CORE", "CORK", "CORM", "CORN", "CORP", "COST", "COSY", "COTE", "COUP",
        "COVE", "COWL", "COZY", "CRAB", "CRAG", "CRAM", "CRAN", "CRAP", "CRAW",
        "CREW", "CRIB", "CRIM", "CROP", "CROW", "CRUD", "CRUX", "CUBE", "CUFF",
        "CULT", "CURB", "CURD", "CURE", "CURL", "CURT", "CUSP", "CUSS", "CUTE",
        "CYAN", "CYST", "DACE", "DADA", "DADO", "DAFT", "DALE", "DAME", "DAMP",
        "DANE", "DANG", "DANK", "DARE", "DARK", "DARN", "DART", "DASH", "DATA",
        "DATE", "DAUB", "DAWN", "DAYS", "DAZE", "DEAD", "DEAF", "DEAL", "DEAN",
        "DEAR", "DEBT", "DECK", "DEED", "DEEM", "DEEP", "DEER", "DEFT", "DEFY",
        "DELI", "DELL", "DEMO", "DENS", "DENT", "DENY", "DESK", "DEWY", "DIAL",
        "DICE", "DIED", "DIET", "DIME", "DINE", "DING", "DINT", "DIRE", "DIRK",
        "DIRT", "DISC", "DISH", "DISK", "DIVE", "DOCK", "DODO", "DOER", "DOES",
        "DOFF", "DOLE", "DOLL", "DOLT", "DOME", "DONE", "DONG", "DOOM", "DOOR",
        "DOPE", "DOPY", "DORK", "DORM", "DOSE", "DOTE", "DOTH", "DOUR", "DOVE",
        "DOWN", "DOZE", "DRAB", "DRAG", "DRAM", "DRAW", "DRAY", "DREW", "DRIP",
        "DROP", "DRUB", "DRUG", "DRUM", "DUAL", "DUCK", "DUCT", "DUDE", "DUDS",
        "DUEL", "DUET", "DUFF", "DUKE", "DULL", "DULY", "DUMB", "DUMP", "DUNE",
        "DUNG", "DUNK", "DUSK", "DUST", "DUTY", "DYAD", "DYED", "DYER", "EACH",
        "EARL", "EARN", "EARS", "EASE", "EAST", "EASY", "EATS", "EAVE", "ECHO",
        "ECRU", "EDDY", "EDGE", "EDGY", "EDIT", "EELS", "EGGS", "EGIS", "EIRE",
        "EKED", "ELAN", "ELMS", "ELSE", "EMIR", "EMIT", "ENDS", "ENVY", "EPIC",
        "ERAS", "ERGO", "ERNE", "ERRS", "ERST", "ETCH", "EURO", "EVEN", "EVER",
        "EVES", "EVIL", "EWER", "EWES", "EXAM", "EXEC", "EXIT", "EXPO", "EYED",
        "EYES", "FACE", "FACT", "FADE", "FADS", "FAIL", "FAIN", "FAIR", "FAKE",
        "FALL", "FAME", "FANG", "FANS", "FARE", "FARM", "FARO", "FAST", "FATE",
        "FATS", "FAUN", "FAWN", "FAZE", "FEAR", "FEAT", "FEED", "FEEL", "FEES",
        "FEET", "FELL", "FELT", "FEND", "FERN", "FEST", "FETE", "FEUD", "FIAT",
        "FIEF", "FIFE", "FIGS", "FILE", "FILL", "FILM", "FIND", "FINE", "FINK",
        "FINN", "FINS", "FIRE", "FIRM", "FIRS", "FISH", "FIST", "FITS", "FIVE",
        "FIXE", "FIZZ", "FLAB", "FLAG", "FLAK", "FLAM", "FLAN", "FLAP", "FLAT",
        "FLAW", "FLAX", "FLAY", "FLEA", "FLED", "FLEE", "FLEW", "FLEX", "FLIP",
        "FLIT", "FLOE", "FLOG", "FLOP", "FLOW", "FLUB", "FLUE", "FLUX", "FOAL",
        "FOAM", "FOBS", "FOCI", "FOES", "FOGS", "FOGY", "FOIL", "FOLD", "FOLK",
        "FOND", "FONT", "FOOD", "FOOL", "FOOT", "FORD", "FORE", "FORK", "FORM",
        "FORT", "FOUL", "FOUR", "FOWL", "FOXY", "FRAT", "FRAY", "FREE", "FRET",
        "FROG", "FROM", "FUEL", "FULL", "FUME", "FUMY", "FUND", "FUNK", "FURL",
        "FURS", "FURY", "FUSE", "FUSS", "FUZE", "FUZZ", "GAFF", "GAGE", "GAGS",
        "GAIN", "GAIT", "GALA", "GALE", "GALL", "GAME", "GAMY", "GANG", "GAPE",
        "GARB", "GASH", "GASP", "GATE", "GAUD", "GAWK", "GAZE", "GEAR", "GEEK",
        "GEES", "GELD", "GELS", "GELT", "GEMS", "GENE", "GENT", "GERM", "GETS",
        "GHEE", "GIBE", "GIFT", "GIGS", "GILD", "GILL", "GILT", "GIMP", "GINS",
        "GIRD", "GIRL", "GIRT", "GIST", "GIVE", "GLAD", "GLEE", "GLEN", "GLIB",
        "GLIM", "GLOB", "GLOM", "GLOP", "GLOW", "GLUE", "GLUG", "GLUM", "GLUT",
        "GNAT", "GNAW", "GOAD", "GOAL", "GOAT", "GOBS", "GODS", "GOER", "GOES",
        "GOLD", "GOLF", "GONE", "GONG", "GOOD", "GOOF", "GOOK", "GOON", "GOOP",
        "GORE", "GORY", "GOSH", "GOTH", "GOUT", "GOWN", "GRAB", "GRAD", "GRAM",
        "GRAN", "GRAY", "GREW", "GREY", "GRID", "GRIM", "GRIN", "GRIP", "GRIT",
        "GROG", "GROK", "GROOM", "GROW", "GRUB", "GRUE", "GRUM", "GUAN", "GUFF",
        "GULF", "GULL", "GULP", "GUMS", "GUNK", "GUNS", "GURU", "GUSH", "GUST",
        "GUTS", "GUYS", "GYMS", "GYRE", "GYRO", "HACK", "HAGS", "HAIL", "HAIR",
        "HAKE", "HALE", "HALF", "HALL", "HALM", "HALO", "HALT", "HAMS", "HAND",
        "HANG", "HANK", "HAPS", "HARD", "HARE", "HARK", "HARM", "HARP", "HART",
        "HASH", "HASP", "HAST", "HATE", "HATH", "HATS", "HAUL", "HAVE", "HAWK",
        "HAWS", "HAYS", "HAZE", "HAZY", "HEAD", "HEAL", "HEAP", "HEAR", "HEAT",
        "HEED", "HEEL", "HEFT", "HEIR", "HELD", "HELL", "HELM", "HELP", "HEMP",
        "HEMS", "HENS", "HERB", "HERD", "HERE", "HERO", "HERS", "HEWN", "HEWS",
        "HICK", "HIDE", "HIED", "HIES", "HIGH", "HIKE", "HILL", "HILT", "HIMS",
        "HIND", "HINT", "HIPS", "HIRE", "HISN", "HISS", "HIST", "HITS", "HIVE",
        "HOAR", "HOAX", "HOBO", "HOBS", "HOCK", "HODS", "HOED", "HOER", "HOES",
        "HOGS", "HOLD", "HOLE", "HOLK", "HOLM", "HOLP", "HOLT", "HOLY", "HOME",
        "HOMO", "HOMY", "HONE", "HONK", "HOOD", "HOOF", "HOOK", "HOOP", "HOOT",
        "HOPE", "HOPS", "HORA", "HORN", "HOSE", "HOST", "HOTS", "HOUR", "HOVE",
        "HOWL", "HOWS", "HUBS", "HUCK", "HUED", "HUES", "HUFF", "HUGE", "HUGS",
        "HULA", "HULK", "HULL", "HUMS", "HUMP", "HUNG", "HUNK", "HUNT", "HURL",
        "HURT", "HUSH", "HUSK", "HUTS", "HYMN", "HYPE", "HYPO", "IAMB", "IBEX",
        "IBIS", "ICED", "ICES", "ICKY", "ICON", "IDEA", "IDES", "IDLE", "IDLY",
        "IDOL", "IDYL", "IFFY", "IGLU", "IKAT", "IKON", "ILLS", "IMAM", "IMPS",
        "INCA", "INCH", "INFO", "INKS", "INKY", "INNS", "INTO", "IONS", "IOTA",
        "IRIS", "IRKS", "IRON", "ISLE", "ISMS", "ITCH", "ITEM", "ITSY", "IVY",
        "JABS", "JACK", "JADE", "JAGS", "JAIL", "JAKE", "JAMB", "JAMS", "JANE",
        "JAPE", "JARS", "JATO", "JAWS", "JAYS", "JAZZ", "JEAN", "JEEP", "JEER",
        "JEES", "JEEZ", "JEFE", "JELL", "JERK", "JEST", "JETS", "JIBE", "JIBS",
        "JIGS", "JILT", "JINK", "JINN", "JINX", "JIVE", "JOBS", "JOCK", "JOEY",
        "JOGS", "JOHN", "JOIN", "JOKE", "JOKY", "JOLT", "JOSH", "JOSS", "JOTA",
        "JOTS", "JOULE", "JOWL", "JOYS", "JUDO", "JUGS", "JUJU", "JUKE", "JULY",
        "JUMP", "JUNE", "JUNK", "JURY", "JUST", "JUTE", "JUTS", "KALE", "KAME",
        "KAMI", "KANA", "KANT", "KAON", "KAPH", "KART", "KATA", "KAYO", "KAYS",
        "KEEL", "KEEN", "KEEP", "KEGS", "KELP", "KELT", "KENO", "KENS", "KENT",
        "KEPI", "KEPT", "KERB", "KERF", "KERN", "KEYS", "KHAN", "KICK", "KIDS",
        "KIKE", "KILL", "KILN", "KILO", "KILT", "KIND", "KING", "KINK", "KIPS",
        "KIRK", "KISS", "KIST", "KITE", "KITH", "KITS", "KIWI", "KNAP", "KNEE",
        "KNEW", "KNIT", "KNOB", "KNOP", "KNOT", "KNOW", "KNUR", "KOAN", "KOBO",
        "KOBS", "KOEL", "KOHL", "KOIS", "KOJI", "KOLA", "KOLO", "KOND", "KONK",
        "KOOK", "KOPH", "KOPS", "KORA", "KORE", "KORS", "KOTO", "KRIS", "KUDO",
        "KUDU", "KUES", "KURU", "KYAK", "KYAR", "KYAT", "KYTE", "LABS", "LACE",
        "LACK", "LACS", "LACY", "LADE", "LADS", "LADY", "LAGS", "LAIC", "LAID",
        "LAIN", "LAIR", "LAKE", "LAKH", "LAKS", "LAMA", "LAMB", "LAME", "LAMP",
        "LAMS", "LAND", "LANE", "LANG", "LANK", "LAPS", "LARD", "LARK", "LARS",
        "LASE", "LASH", "LASS", "LAST", "LATE", "LATH", "LATS", "LAUD", "LAVA",
        "LAVE", "LAWS", "LAYS", "LAZE", "LAZY", "LEAD", "LEAF", "LEAK", "LEAN",
        "LEAP", "LEAR", "LEAS", "LECH", "LEEK", "LEER", "LEES", "LEET", "LEFT",
        "LEGS", "LEHR", "LEIS", "LEKE", "LEKS", "LEKU", "LEND", "LENO", "LENS",
        "LENT", "LEPT", "LESS", "LEST", "LETS", "LEUD", "LEVA", "LEVO", "LEVY",
        "LEWD", "LEYS", "LIAR", "LIAS", "LIBS", "LICE", "LICH", "LICK", "LIDO",
        "LIDS", "LIED", "LIEN", "LIER", "LIES", "LIEU", "LIFE", "LIFT", "LIKE",
        "LILT", "LILY", "LIMA", "LIMB", "LIME", "LIMN", "LIMO", "LIMP", "LIMY",
        "LINE", "LING", "LINK", "LINN", "LINO", "LINS", "LINT", "LINY", "LION",
        "LIPA", "LIPE", "LIPS", "LIRE", "LIRI", "LISP", "LIST", "LITE", "LITS",
        "LITU", "LIVE", "LOAD", "LOAF", "LOAM", "LOAN", "LOBE", "LOBO", "LOBS",
        "LOCA", "LOCH", "LOCI", "LOCK", "LOCO", "LODE", "LOFT", "LOGE", "LOGO",
        "LOGS", "LOGY", "LOIN", "LOLL", "LONE", "LONG", "LOOK", "LOOM", "LOON",
        "LOOP", "LOOR", "LOOS", "LOOT", "LOPE", "LOPS", "LORD", "LORE", "LORN",
        "LORY", "LOSE", "LOSS", "LOST", "LOTA", "LOTH", "LOTI", "LOTS", "LOUD",
        "LOUP", "LOUR", "LOUT", "LOVE", "LOWE", "LOWS", "LUAU", "LUBE", "LUCE",
        "LUCK", "LUDE", "LUES", "LUFF", "LUGE", "LUGS", "LULL", "LULU", "LUMP",
        "LUMS", "LUNA", "LUNE", "LUNG", "LUNK", "LUNT", "LUNY", "LURE", "LURK",
        "LUSH", "LUST", "LUTE", "LUTZ", "LUXE", "LWEI", "LYCH", "LYES", "LYNX",
        "LYRE", "LYSE", "MACE", "MACH", "MACK", "MACS", "MADE", "MADS", "MAGE",
        "MAGI", "MAGS", "MAID", "MAIL", "MAIM", "MAIN", "MAIR", "MAKE", "MAKO",
        "MALE", "MALL", "MALM", "MALT", "MAMA", "MANA", "MANE", "MANO", "MANS",
        "MANY", "MAPS", "MARA", "MARC", "MARE", "MARK", "MARL", "MARS", "MART",
        "MASH", "MASK", "MASS", "MAST", "MATE", "MATH", "MATS", "MATT", "MAUD",
        "MAUL", "MAUN", "MAUT", "MAWN", "MAWS", "MAXI", "MAYA", "MAYO", "MAYS",
        "MAZE", "MAZY", "MEAD", "MEAL", "MEAN", "MEAT", "MEDS", "MEED", "MEEK",
        "MEET", "MEGA", "MELD", "MELL", "MELO", "MELT", "MEME", "MEMO", "MEMS",
        "MEND", "MENO", "MENU", "MEOU", "MEOW", "MERC", "MERE", "MERK", "MERL",
        "MESA", "MESH", "MESS", "META", "METE", "METH", "MEWL", "MEWS", "MEZE",
        "MHOS", "LIBS", "MICA", "MICE", "MICK", "MICS", "MIDI", "MIDS", "MIEN",
        "MIFF", "MIGG", "MIGS", "MIKE", "MILD", "MILE", "MILK", "MILL", "MILO",
        "MILS", "MILT", "MIME", "MINA", "MIND", "MINE", "MING", "MINI", "MINK",
        "MINO", "MINT", "MINX", "MIRE", "MIRI", "MIRK", "MIRS", "MIRY", "MISE",
        "MISO", "MISS", "MIST", "MITE", "MITT", "MITY", "MIXT", "MOAN", "MOAS",
        "MOAT", "MOBS", "MOCK", "MOCS", "MODE", "MODI", "MODS", "MOGS", "MOIL",
        "MOJO", "MOKE", "MOLA", "MOLD", "MOLE", "MOLL", "MOLT", "MOLY", "MOME",
        "MOMI", "MOMS", "MONK", "MONO", "MONS", "MONY", "MOOD", "MOOL", "MOON",
        "MOOR", "MOOS", "MOOT", "MOPE", "MOPS", "MOPY", "MORA", "MORE", "MORN",
        "MORS", "MORT", "MOSH", "MOSK", "MOSS", "MOST", "MOTE", "MOTH", "MOTS",
        "MOTT", "MOUE", "MOVE", "MOWN", "MOWS", "MOXA", "MOZO", "MUCH", "MUCK",
        "MUDS", "MUFF", "MUGG", "MUGS", "MULE", "MULL", "MUMM", "MUMP", "MUMS",
        "MUMU", "MUNI", "MUNS", "MUON", "MURA", "MURE", "MURK", "MURR", "MUSE",
        "MUSH", "MUSK", "MUSS", "MUST", "MUTE", "MUTS", "MUTT", "MYCS", "MYNA",
        "MYTH", "NAAN", "NABE", "NABS", "NADA", "NAFF", "NAGS", "NAIF", "NAIL",
        "NAME", "NANA", "NANS", "NAOI", "NAOS", "NAPA", "NAPE", "NAPS", "NARC",
        "NARD", "NARK", "NARY", "NAVE", "NAVY", "NAYS", "NEAP", "NEAR", "NEAT",
        "NEBS", "NECK", "NEED", "NEEM", "NEEP", "NEGS", "NEIF", "NEMA", "NENE",
        "NEON", "NERD", "NERK", "NESH", "NESS", "NEST", "NETS", "NETT", "NEUK",
        "NEUM", "NEVE", "NEVI", "NEWS", "NEWT", "NEXT", "NIBS", "NICE", "NICK",
        "NIDE", "NIDI", "NIGH", "NILL", "NILS", "NIMB", "NIMS", "NINE", "NIPA",
        "NIPS", "NISI", "NITE", "NITS", "NIXE", "NIXY", "NOAH", "NOBS", "NOCK",
        "NODE", "NODI", "NODS", "NOEL", "NOES", "NOGG", "NOGS", "NOIL", "NOIR",
        "NOLE", "NOLL", "NOLO", "NOMA", "NOME", "NOMS", "NONA", "NONE", "NOOK",
        "NOON", "NOPE", "NORI", "NORM", "NOSE", "NOSH", "NOSY", "NOTA", "NOTE",
        "NOUN", "NOUP", "NOUS", "NOVA", "NOWS", "NOWT", "NUBS", "NUDE", "NUFF",
        "NUGS", "NUKE", "NULL", "NUMB", "NUNS", "NURD", "NURL", "NURS", "NUTS",
        "OAFS", "OAKS", "OAKY", "OARS", "OAST", "OATH", "OATS", "OBAS", "OBES",
        "OBEY", "OBIA", "OBIS", "OBIT", "OBOE", "OBOL", "OCAS", "ODAS", "ODDS",
        "ODEA", "ODES", "ODIC", "ODOR", "ODYL", "OFAY", "OFFS", "OGAM", "OGEE",
        "OGLE", "OGRE", "OHED", "OHIA", "OHMS", "OILS", "OILY", "OINK", "OKAS",
        "OKAY", "OKEH", "OKES", "OKRA", "OLDS", "OLDY", "OLEA", "OLEO", "OLES",
        "OLIO", "OLLA", "OMEN", "OMER", "OMIT", "ONCE", "ONES", "ONLY", "ONOS",
        "ONTO", "ONUS", "ONYX", "OOHS", "OOMS", "OONS", "OONT", "OOPS", "OOSE",
        "OOSY", "OOTS", "OOZE", "OOZY", "OPAH", "OPAL", "OPED", "OPEN", "OPES",
        "OPTS", "OPUS", "ORAD", "ORAL", "ORBS", "ORBY", "ORCA", "ORCS", "ORDO",
        "ORES", "ORGY", "ORLE", "ORRA", "ORTS", "ORYX", "ORZO", "OSAR", "OSES",
        "OSSA", "OTIC", "OTTO", "OUCH", "OUDS", "OUPH", "OURS", "OUST", "OUTS",
        "OUZO", "OVAL", "OVEN", "OVER", "OVUM", "OWED", "OWES", "OWLS", "OWLY",
        "OWNS", "OWSE", "OXEN", "OXES", "OXID", "OXIM", "OYER", "OYES", "OYEZ",
        "PACE", "PACK", "PACS", "PACT", "PACY", "PADI", "PADS", "PAGE", "PAID",
        "PAIK", "PAIL", "PAIN", "PAIR", "PALE", "PALL", "PALM", "PALP", "PALS",
        "PALY", "PAMS", "PANE", "PANG", "PANS", "PANT", "PAPA", "PAPS", "PARA",
        "PARD", "PARE", "PARK", "PARR", "PARS", "PART", "PASE", "PASH", "PASS",
        "PAST", "PATE", "PATH", "PATS", "PATY", "PAVE", "PAWL", "PAWN", "PAWS",
        "PAYS", "PEAG", "PEAK", "PEAL", "PEAN", "PEAR", "PEAS", "PEAT", "PECH",
        "PECK", "PECS", "PEDS", "PEED", "PEEK", "PEEL", "PEEN", "PEEP", "PEER",
        "PEES", "PEGS", "PEHS", "PEIN", "PEKE", "PELA", "PELE", "PELF", "PELL",
        "PELT", "PEND", "PENE", "PENI", "PENK", "PENS", "PENT", "PEON", "PEPO",
        "PEPS", "PERE", "PERI", "PERK", "PERM", "PERP", "PERT", "PERV", "PESO",
        "PEST", "PETS", "PEWS", "PFFT", "PFUI", "PHAT", "PHEW", "PHIS", "PHIZ",
        "PHOH", "PHON", "PHOT", "PHUT", "PIAL", "PIAN", "PIAS", "PICA", "PICE",
        "PICK", "PICS", "PIED", "PIER", "PIES", "PIGS", "PIKA", "PIKE", "PIKI",
        "PILE", "PILI", "PILL", "PILY", "PIMA", "PIMP", "PINA", "PINE", "PING",
        "PINK", "PINS", "PINT", "PINY", "PION", "PIPE", "PIPI", "PIPS", "PIPY",
        "PIRN", "PISH", "PISO", "PISS", "PITA", "PITH", "PITS", "PITY", "PIXS",
        "PIXY", "PLAN", "PLAT", "PLAY", "PLEA", "PLEB", "PLED", "PLEW", "PLEX",
        "PLIE", "PLOD", "PLOP", "PLOT", "PLOW", "PLOY", "PLUG", "PLUM", "PLUS",
        "POCK", "POCO", "PODS", "POEM", "POET", "POGY", "POIS", "POKE", "POKY",
        "POLE", "POLL", "POLO", "POLS", "POLY", "POME", "POMO", "POMP", "POMS",
        "POND", "PONE", "PONG", "PONS", "PONY", "POOD", "POOF", "POOH", "POOL",
        "POON", "POOP", "POOR", "POOS", "POPE", "POPS", "PORE", "PORK", "PORN",
        "PORT", "POSE", "POSH", "POST", "POSY", "POTS", "POUF", "POUR", "POUT",
        "POWS", "POXY", "PRAM", "PRAO", "PRAT", "PRAU", "PRAY", "PREE", "PREM",
        "PREP", "PREX", "PREY", "PRIG", "PRIM", "PROA", "PROB", "PROD", "PROF",
        "PROG", "PROM", "PROP", "PROS", "PROW", "PSIS", "PSST", "PTUI", "PUBS",
        "PUCE", "PUCK", "PUDS", "PUFF", "PUGH", "PUGS", "PUJA", "PUKE", "PULA",
        "PULE", "PULI", "PULK", "PULL", "PULP", "PULS", "PULU", "PULY", "PUMA",
        "PUMP", "PUNA", "PUNG", "PUNK", "PUNS", "PUNT", "PUNY", "PUPA", "PUPS",
        "PUPU", "PURE", "PURI", "PURL", "PURR", "PURS", "PUSH", "PUSS", "PUTS",
        "PUTT", "PUTZ", "PYAS", "PYES", "PYIC", "PYIN", "PYRE", "PYRO", "QADI",
        "QAID", "QATS", "QOPH", "QUAD", "QUAG", "QUAI", "QUAY", "QUEY", "QUID",
        "QUIN", "QUIP", "QUIT", "QUIZ", "QUOD", "RACE", "RACK", "RACY", "RADS",
        "RAFF", "RAFT", "RAGA", "RAGE", "RAGG", "RAGS", "RAIA", "RAID", "RAIL",
        "RAIN", "RAIS", "RAJA", "RAKE", "RAKI", "RAKU", "RALE", "RAMI", "RAMP",
        "RAMS", "RAND", "RANG", "RANI", "RANK", "RANT", "RAPE", "RAPS", "RAPT",
        "RARE", "RASE", "RASH", "RASP", "RATE", "RATH", "RATO", "RATS", "RAVE",
        "RAWS", "RAYA", "RAYS", "RAZE", "RAZZ", "READ", "REAL", "REAM", "REAP",
        "REAR", "REBS", "RECK", "RECS", "REDD", "REDE", "REDO", "REDS", "REED",
        "REEF", "REEK", "REEL", "REES", "REFS", "REFT", "REGS", "REIF", "REIN",
        "REIS", "REMS", "REND", "RENT", "REPO", "REPP", "REPS", "RESH", "REST",
        "RETE", "RETS", "REVS", "RHEA", "RHOS", "RHUS", "RIAL", "RIAS", "RIBS",
        "RICE", "RICH", "RICK", "RIDE", "RIDS", "RIFE", "RIFF", "RIFS", "RIFT",
        "RIGS", "RILE", "RILL", "RIME", "RIMS", "RIMY", "RIND", "RING", "RINK",
        "RINS", "RIOT", "RIPE", "RIPS", "RISE", "RISK", "RITE", "RITZ", "ROAD",
        "ROAM", "ROAN", "ROAR", "ROBE", "ROBS", "ROCK", "RODE", "RODS", "ROES",
        "ROIL", "ROLE", "ROLF", "ROLL", "ROMP", "ROMS", "ROOD", "ROOF", "ROOK",
        "ROOM", "ROOT", "ROPE", "ROPY", "ROSE", "ROSY", "ROTA", "ROTE", "ROTI",
        "ROTL", "ROTO", "ROTS", "ROUE", "ROUT", "ROUX", "ROVE", "ROWS", "RUBE",
        "RUBS", "RUBY", "RUCK", "RUDD", "RUDE", "RUED", "RUER", "RUES", "RUFF",
        "RUGA", "RUGS", "RUIN", "RULE", "RULY", "RUMP", "RUMS", "RUNE", "RUNG",
        "RUNS", "RUNT", "RUSE", "RUSH", "RUSK", "RUST", "RUTH", "RUTS", "RYAS",
        "RYES", "RYKE", "RYND", "RYOT", "SABE", "SABS", "SACK", "SACS", "SADE",
        "SADI", "SAFE", "SAGA", "SAGE", "SAGO", "SAGS", "SAGY", "SAID", "SAIL",
        "SAIN", "SAKE", "SAKI", "SALE", "SALL", "SALP", "SALS", "SALT", "SAME",
        "SAMP", "SAND", "SANE", "SANG", "SANK", "SANS", "SAPS", "SARD", "SARI",
        "SARK", "SASH", "SASS", "SATE", "SATI", "SAUL", "SAVE", "SAWN", "SAWS",
        "SAYS", "SCAB", "SCAD", "SCAG", "SCAM", "SCAN", "SCAR", "SCAT", "SCOP",
        "SCOT", "SCOW", "SCRY", "SCUD", "SCUM", "SCUP", "SCUT", "SEAL", "SEAM",
        "SEAR", "SEAS", "SEAT", "SECS", "SECT", "SEED", "SEEK", "SEEL", "SEEM",
        "SEEN", "SEEP", "SEER", "SEES", "SEGO", "SEGS", "SEIF", "SEIS", "SELF",
        "SELL", "SEME", "SEMI", "SEND", "SENE", "SENT", "SEPT", "SERA", "SERE",
        "SERF", "SERS", "SETA", "SETS", "SETT", "SEWN", "SEWS", "SEXT", "SEXY",
        "SHAD", "SHAG", "SHAH", "SHAM", "SHAT", "SHAW", "SHAY", "SHEA", "SHED",
        "SHES", "SHEW", "SHIM", "SHIN", "SHIP", "SHIV", "SHMO", "SHOD", "SHOE",
        "SHOG", "SHOO", "SHOP", "SHOT", "SHOW", "SHRI", "SHUL", "SHUN", "SHUT",
        "SHWA", "SIAL", "SIBB", "SIBS", "SICE", "SICK", "SICS", "SIDE", "SIDH",
        "SIFT", "SIGH", "SIGN", "SIKA", "SIKE", "SILD", "SILK", "SILL", "SILO",
        "SILT", "SIMA", "SIMP", "SIMS", "SINE", "SING", "SINH", "SINK", "SINS",
        "SIPE", "SIPS", "SIRE", "SIRS", "SITE", "SITH", "SITS", "SIZE", "SIZY",
        "SKAG", "SKAS", "SKAT", "SKEG", "SKEE", "SKEP", "SKEW", "SKID", "SKIM",
        "SKIN", "SKIP", "SKIS", "SKIT", "SKUA", "SLAB", "SLAG", "SLAM", "SLAP",
        "SLAT", "SLAW", "SLAY", "SLED", "SLEW", "SLID", "SLIM", "SLIP", "SLIT",
        "SLOB", "SLOE", "SLOG", "SLOP", "SLOT", "SLOW", "SLUB", "SLUE", "SLUG",
        "SLUM", "SLUR", "SLUT", "SMEW", "SMIT", "SMOG", "SMUG", "SMUT", "SNAG",
        "SNAP", "SNAW", "SNED", "SNIB", "SNIP", "SNIT", "SNOB", "SNOG", "SNOT",
        "SNOW", "SNUB", "SNUG", "SNYE", "SOAK", "SOAP", "SOAR", "SOBS", "SOCA",
        "SOCK", "SODA", "SODS", "SOFA", "SOFT", "SOIL", "SOJA", "SOKE", "SOLA",
        "SOLD", "SOLE", "SOLI", "SOLO", "SOLS", "SOMA", "SOME", "SOMS", "SONE",
        "SONG", "SONS", "SOOK", "SOON", "SOOT", "SOPH", "SOPS", "SORA", "SORB",
        "SORD", "SORE", "SORI", "SORN", "SORT", "SOTH", "SOTS", "SOUK", "SOUL",
        "SOUP", "SOUR", "SOUS", "SOWN", "SOWS", "SOYA", "SOYS", "SPAE", "SPAM",
        "SPAN", "SPAR", "SPAS", "SPAT", "SPAY", "SPAZ", "SPEC", "SPED", "SPEW",
        "SPIC", "SPIN", "SPIT", "SPIV", "SPOT", "SPRY", "SPUD", "SPUE", "SPUN",
        "SPUR", "SRIS", "STAB", "STAG", "STAR", "STAT", "STAW", "STAY", "STEM",
        "STEP", "STET", "STEW", "STEY", "STIR", "STOA", "STOB", "STOP", "STOT",
        "STOW", "STUB", "STUD", "STUM", "STUN", "STYE", "SUBA", "SUBS", "SUCH",
        "SUCK", "SUDS", "SUED", "SUER", "SUES", "SUET", "SUGH", "SUIT", "SULK",
        "SULU", "SUMO", "SUMP", "SUMS", "SUNG", "SUNK", "SUNN", "SUNS", "SUPE",
        "SUPS", "SUQS", "SURA", "SURD", "SURE", "SURF", "SUSS", "SWAB", "SWAG",
        "SWAM", "SWAN", "SWAP", "SWAT", "SWAY", "SWIG", "SWIM", "SWOB", "SWOP",
        "SWOT", "SWUM", "SYBO", "SYCE", "SYKE", "SYLI", "SYNC", "SYNE", "SYPH",
        "TABS", "TABU", "TACE", "TACH", "TACK", "TACO", "TACT", "TADS", "TAEL",
        "TAGS", "TAHA", "TAIL", "TAIN", "TAJ", "TAKE", "TALA", "TALC", "TALE",
        "TALI", "TALK", "TALL", "TAME", "TAMP", "TAMS", "TANG", "TANK", "TANS",
        "TAOS", "TAPA", "TAPE", "TAPS", "TARE", "TARN", "TARO", "TARP", "TARS",
        "TART", "TASK", "TASS", "TATE", "TATS", "TAUS", "TAUT", "TAVS", "TAWS",
        "TAXA", "TAXI", "TEAK", "TEAL", "TEAM", "TEAR", "TEAS", "TEAT", "TECH",
        "TEDS", "TEDY", "TEED", "TEEL", "TEEM", "TEEN", "TEES", "TEFF", "TEGG",
        "TEGS", "TEGU", "TEHR", "TELA", "TELD", "TELE", "TELL", "TELS", "TEMP",
        "TEND", "TENS", "TENT", "TEPA", "TERM", "TERN", "TEST", "TETH", "TETS",
        "TEWS", "TEXT", "THAE", "THAN", "THAT", "THAW", "THEE", "THEM", "THEN",
        "THEW", "THEY", "THIN", "THIO", "THIR", "THIS", "THOU", "THRO", "THRU",
        "THUD", "THUG", "THUS", "TICK", "TICS", "TIDE", "TIDY", "TIED", "TIER",
        "TIES", "TIFF", "TIKE", "TIKI", "TILE", "TILL", "TILS", "TILT", "TIME",
        "TINE", "TING", "TINS", "TINT", "TINY", "TIPI", "TIPS", "TIRE", "TIRL",
        "TIRO", "TITI", "TITS", "TIVY", "TOAD", "TOBY", "TODS", "TODY", "TOEA",
        "TOED", "TOES", "TOFF", "TOFT", "TOFU", "TOGA", "TOGS", "TOIL", "TOIT",
        "TOKE", "TOLA", "TOLD", "TOLE", "TOLL", "TOLT", "TOLU", "TOMB", "TOME",
        "TOMS", "TONE", "TONG", "TONS", "TONY", "TOOK", "TOOL", "TOOM", "TOON",
        "TOOT", "TOPE", "TOPH", "TOPI", "TOPO", "TOPS", "TORA", "TORC", "TORE",
        "TORI", "TORN", "TORO", "TORR", "TORS", "TORT", "TORY", "TOSH", "TOSS",
        "TOST", "TOTE", "TOTS", "TOUR", "TOUT", "TOWN", "TOWS", "TOWY", "TOYO",
        "TOYS", "TRAD", "TRAM", "TRAP", "TRAY", "TREE", "TREF", "TREK", "TRES",
        "TRET", "TREW", "TRIG", "TRIM", "TRIO", "TRIP", "TROD", "TROG", "TROP",
        "TROT", "TROW", "TROY", "TRUE", "TRUG", "TSAR", "TSKS", "TUBA", "TUBE",
        "TUBS", "TUCK", "TUFA", "TUFF", "TUFT", "TUGS", "TUIS", "TULE", "TUMP",
        "TUNA", "TUNE", "TUNG", "TUNS", "TUPS", "TURD", "TURF", "TURK", "TURN",
        "TUSH", "TUSK", "TUTS", "TUTU", "TWAE", "TWAS", "TWAT", "TWEE", "TWIG",
        "TWIN", "TWIT", "TWOS", "TYEE", "TYER", "TYES", "TYIN", "TYKE", "TYNE",
        "TYPE", "TYPO", "TYPP", "TYPY", "TYRE", "TYRO", "TZAR", "UDON", "UDOS",
        "UGHS", "UKES", "ULAN", "ULNA", "ULUS", "ULVA", "UMBO", "UMPS", "UNAI",
        "UNAU", "UNBE", "UNCI", "UNCO", "UNDE", "UNDO", "UNDY", "UNIT", "UNTO",
        "UPAS", "UPBY", "UPDO", "UPON", "URBS", "URDS", "UREA", "URGE", "URIC",
        "URNS", "URPS", "URSA", "URUS", "USED", "USER", "USES", "UTAS", "UTES",
        "UVAE", "UVAS", "UVEA", "VACS", "VAGI", "VAIL", "VAIN", "VAIR", "VALE",
        "VAMP", "VANE", "VANG", "VANS", "VARA", "VARS", "VARY", "VASA", "VASE",
        "VAST", "VATS", "VATU", "VAUS", "VAVS", "VAWS", "VEAL", "VEEP", "VEER",
        "VEES", "VEGA", "VEIL", "VEIN", "VELA", "VELD", "VENA", "VEND", "VENT",
        "VERA", "VERB", "VERT", "VERY", "VEST", "VETO", "VETS", "VEXT", "VIAE",
        "VIAL", "VIAS", "VIBE", "VICE", "VIDE", "VIDS", "VIED", "VIER", "VIES",
        "VIEW", "VIGA", "VIGS", "VILE", "VILL", "VIMS", "VINA", "VINE", "VINO",
        "VINS", "VINY", "VIOL", "VIRE", "VIRL", "VISA", "VISE", "VITA", "VIVA",
        "VIVE", "VLEI", "VOES", "VOID", "VOLE", "VOLT", "VOTE", "VOWS", "VROW",
        "VUGG", "VUGH", "VUGS", "VULN", "WABS", "WACK", "WADE", "WADI", "WADS",
        "WADY", "WAES", "WAFF", "WAFT", "WAGE", "WAGS", "WAIF", "WAIL", "WAIN",
        "WAIR", "WAIT", "WAKE", "WALE", "WALK", "WALL", "WALY", "WAME", "WAND",
        "WANE", "WANS", "WANT", "WANY", "WAPS", "WARD", "WARE", "WARK", "WARM",
        "WARN", "WARP", "WARS", "WART", "WARY", "WASH", "WASP", "WAST", "WATS",
        "WATT", "WAUK", "WAUL", "WAUR", "WAVE", "WAVY", "WAWL", "WAWS", "WAXY",
        "WAYS", "WEAK", "WEAL", "WEAN", "WEAR", "WEBS", "WEDS", "WEED", "WEEK",
        "WEEL", "WEEN", "WEEP", "WEER", "WEES", "WEET", "WEFT", "WEIR", "WEKA",
        "WELD", "WELL", "WELT", "WEND", "WENS", "WENT", "WEPT", "WERE", "WERT",
        "WEST", "WETS", "WHAM", "WHAP", "WHAT", "WHEE", "WHEN", "WHET", "WHEW",
        "WHEY", "WHID", "WHIG", "WHIM", "WHIN", "WHIP", "WHIR", "WHIT", "WHIZ",
        "WHOA", "WHOM", "WHOP", "WHOT", "WHOW", "WHUP", "WHYS", "WICH", "WICK",
        "WIDE", "WIFE", "WIGS", "WILD", "WILE", "WILL", "WILT", "WILY", "WIMP",
        "WIND", "WINE", "WING", "WINK", "WINO", "WINS", "WINY", "WIPE", "WIRE",
        "WIRY", "WISE", "WISH", "WISP", "WISS", "WIST", "WITE", "WITH", "WITS",
        "WIVE", "WOAD", "WOES", "WOGS", "WOKE", "WOKS", "WOLD", "WOLF", "WOMB",
        "WONK", "WONS", "WONT", "WOOD", "WOOF", "WOOL", "WOOS", "WOPS", "WORD",
        "WORE", "WORK", "WORM", "WORN", "WORT", "WOST", "WOTS", "WOVE", "WOWS",
        "WRAN", "WRAP", "WREN", "WRIT", "WUSS", "WYCH", "WYES", "WYLE", "WYND",
        "WYNN", "WYNS", "WYTE", "XYST", "YACK", "YAGE", "YAGI", "YAGS", "YAHS",
        "YAKS", "YALD", "YAMS", "YANG", "YANK", "YAPS", "YARD", "YARE", "YARN",
        "YAUD", "YAUP", "YAWL", "YAWN", "YAWP", "YAWS", "YAYS", "YEAH", "YEAN",
        "YEAR", "YEAS", "YECH", "YELD", "YELK", "YELL", "YELP", "YENS", "YEPS",
        "YERK", "YESK", "YEST", "YETI", "YETT", "YEUK", "YEWS", "YIDS", "YILL",
        "YINS", "YIPE", "YIPS", "YIRD", "YIRK", "YIRR", "YITE", "YLEM", "YOBS",
        "YOCK", "YODE", "YODH", "YODS", "YOGA", "YOGH", "YOGI", "YOKE", "YOKS",
        "YOLK", "YOND", "YONI", "YONT", "YOOF", "YOOP", "YORE", "YORK", "YOUK",
        "YOUR", "YOUS", "YOWE", "YOWL", "YOWS", "YUAN", "YUCA", "YUCH", "YUCK",
        "YUFT", "YUGA", "YUGS", "YUKE", "YUKO", "YUKS", "YULE", "YUPS", "YURT",
        "YUTZ", "YWIS", "ZAGS", "ZANY", "ZAPS", "ZARF", "ZEAL", "ZEBU", "ZEDS",
        "ZEES", "ZEIN", "ZEKS", "ZELS", "ZEPS", "ZERK", "ZERO", "ZEST", "ZETA",
        "ZIGS", "ZILL", "ZINC", "ZINE", "ZING", "ZINS", "ZIPS", "ZITI", "ZITS",
        "ZOEA", "ZOIC", "ZONA", "ZONE", "ZONK", "ZOOM", "ZOON", "ZOOS", "ZORI",
        "ZOUK", "ZYME",
        "ABOUT", "ABOVE", "ANGEL", "APPLE", "BEACH", "BERRY", "BIRTH", "BLACK",
        "BOARD", "BRAIN", "BREAD", "BREAK", "BRICK", "BRIDE", "LIGHT", "NIGHT",
        "WATER", "STONE", "TABLE", "CHAIR", "PAPER", "MUSIC", "HEART", "HOUSE",
        "WORLD", "SPACE", "SOUND", "COLOR", "GREEN", "WHITE", "BROWN", "CLEAN",
        "CLEAR", "CLOSE", "COURT", "CRAFT", "CROWN", "DANCE", "DREAM", "DRINK",
        "EARTH", "FIELD", "FLAME", "FLOOR", "FRUIT", "GLASS", "GRACE", "GRAIN",
        "GRAND", "GRASS", "GREAT", "GREEN", "GROUND", "GROUP", "GUARD", "GUEST",
        "GUIDE", "HAPPY", "HEAVY", "HORSE", "HOTEL", "HUMAN", "IMAGE", "INDEX",
        "INNER", "ISSUE", "JOINT", "JUDGE", "JUICE", "KNOWN", "LARGE", "LASER",
        "LATER", "LAUGH", "LAYER", "LEARN", "LEASE", "LEAST", "LEAVE", "LEGAL",
        "LEVEL", "LIMIT", "LOCAL", "LOGIC", "LOOSE", "LOVER", "LOWER", "LUCKY",
        "LUNCH", "MAGIC", "MAJOR", "MAKER", "MARCH", "MATCH", "MAYOR", "MEDIA",
        "METAL", "METER", "MIGHT", "MINOR", "MODEL", "MONEY", "MONTH", "MORAL",
        "MOTOR", "MOUNT", "MOUSE", "MOUTH", "MOVIE", "MUSIC", "NERVE", "NEVER",
        "NEWLY", "NIGHT", "NOISE", "NORTH", "NOTED", "NOVEL", "NURSE", "OCEAN",
        "OFFER", "OFTEN", "ORDER", "OTHER", "OUGHT", "OWNER", "PAINT", "PANEL",
        "PAPER", "PARTY", "PEACE", "PETER", "PHASE", "PHONE", "PHOTO", "PIECE",
        "PILOT", "PITCH", "PLACE", "PLAIN", "PLANE", "PLANT", "PLATE", "POINT",
        "POUND", "POWER", "PRESS", "PRICE", "PRIDE", "PRIME", "PRINT", "PRIOR",
        "PRIZE", "PROOF", "PROUD", "PROVE", "QUEEN", "QUICK", "QUIET", "QUITE",
        "RADIO", "RAISE", "RANGE", "RAPID", "RATIO", "REACH", "REACT", "READY",
        "REFER", "RIGHT", "RIVAL", "RIVER", "ROBOT", "ROMAN", "ROUGH", "ROUND",
        "ROUTE", "ROYAL", "RURAL", "SCALE", "SCENE", "SCOPE", "SCORE", "SENSE",
        "SERVE", "SEVEN", "SHALL", "SHAPE", "SHARE", "SHARP", "SHEET", "SHELF",
        "SHELL", "SHIFT", "SHIRT", "SHOCK", "SHOOT", "SHORT", "SHOWN", "SIGHT",
        "SINCE", "SIXTH", "SIXTY", "SIZED", "SKILL", "SLEEP", "SLIDE", "SMALL",
        "SMART", "SMILE", "SMITH", "SMOKE", "SOLID", "SOLVE", "SORRY", "SOUND",
        "SOUTH", "SPACE", "SPARE", "SPEAK", "SPEED", "SPEND", "SPENT", "SPLIT",
        "SPOKE", "SPORT", "STAFF", "STAGE", "STAKE", "STAND", "START", "STATE",
        "STEAM", "STEEL", "STICK", "STILL", "STOCK", "STONE", "STOOD", "STORE",
        "STORM", "STORY", "STRIP", "STUCK", "STUDY", "STUFF", "STYLE", "SUGAR",
        "SUITE", "SUPER", "SWEET", "TABLE", "TAKEN", "TASTE", "TAXES", "TEACH",
        "TEETH", "TERRY", "TEXAS", "THANK", "THEFT", "THEIR", "THEME", "THERE",
        "THESE", "THICK", "THING", "THINK", "THIRD", "THOSE", "THREE", "THREW",
        "THROW", "TIGHT", "TIMES", "TIRED", "TITLE", "TODAY", "TOPIC", "TOTAL",
        "TOUCH", "TOUGH", "TOWER", "TRACK", "TRADE", "TRAIN", "TREAT", "TREND",
        "TRIAL", "TRIED", "TRIES", "TRUCK", "TRULY", "TRUST", "TRUTH", "TWICE",
        "UNDER", "UNDUE", "UNION", "UNITY", "UNTIL", "UPPER", "UPSET", "URBAN",
        "USAGE", "USUAL", "VALID", "VALUE", "VIDEO", "VIRUS", "VISIT", "VITAL",
        "VOICE", "WASTE", "WATCH", "WATER", "WHEEL", "WHERE", "WHICH", "WHILE",
        "WHITE", "WHOLE", "WHOSE", "WOMAN", "WOMEN", "WORLD", "WORRY", "WORSE",
        "WORST", "WORTH", "WOULD", "WOUND", "WRITE", "WRONG", "WROTE", "YIELD",
        "YOUNG", "YOUTH", "FRIEND", "SHADOW", "SUMMER", "WINTER", "SPRING",
        "AUTUMN", "SILVER", "GOLDEN", "BRIGHT", "CIRCLE", "BRIDGE", "GARDEN",
        "FOREST", "MARKET", "STREET", "WINDOW", "MIRROR", "SCHOOL", "LETTER",
        "NUMBER", "OFFICE", "PERSON", "REASON", "SEASON", "SECOND", "SIGNAL",
        "SPIRIT", "STREAM", "SYSTEM", "TARGET", "TEMPLE", "THEORY", "THREAD",
        "TICKET", "TIMBER", "TONGUE", "TRAVEL", "TROUBLE", "VALLEY", "VESSEL",
        "VISION", "WEIGHT", "WONDER", "WRITER", "YELLOW", "ENSUES", "EVERY",
    }
)

_TRIVIAL_COMPOUND_SUFFIXES: frozenset[str] = frozenset(
    {
        "ER", "ERS", "ED", "ES", "ING", "LY", "NESS", "MENT", "TION", "SION",
        "ABLE", "IBLE", "LESS", "FUL", "ISH", "IST", "ISM", "ITY", "OUS",
        "AL", "EN", "RY", "TY", "TH",
    }
)
_TRIVIAL_COMPOUND_PREFIXES: frozenset[str] = frozenset(
    {"UN", "RE", "DE", "EX", "PRE", "DIS", "MIS", "NON"}
)

# Curated -ER/-OR agentive & comparative double-reading pivots.
# Tuple format: (WORD, literal_or_lexical_sense, double_reading_sense, stem)
_AGENTIVE_ER_READINGS: dict[str, tuple[str, str, str]] = {
    "FLOWER": ("a garden bloom", "something that flows, such as a river", "FLOW"),
    "NUMBER": ("a mathematical figure", "more numb or deadened", "NUMB"),
    "BANKER": ("a financial executive", "one who banks on a turn or deposits", "BANK"),
    "DRESSER": ("a bedroom chest of drawers", "one who puts on clothes", "DRESS"),
    "TENDER": ("gentle or legal currency", "one who tends, or more affectionate", "TEND"),
    "RANGER": ("a park or forest warden", "one who ranges or wanders", "RANGE"),
    "SHOWER": ("a rainfall or bathroom spray", "one who puts things on display", "SHOW"),
    "BUMPER": ("a car's protective fender", "something that bumps, or unusually large", "BUMP"),
    "COUNTER": ("a kitchen or shop surface", "one who counts", "COUNT"),
    "DRAWER": ("a sliding desk compartment", "one who sketches", "DRAW"),
    "BATTER": ("pancake mixture", "one who swings at pitches", "BAT"),
    "SLIPPER": ("cozy indoor footwear", "one who slides on ice", "SLIP"),
    "JUMPER": ("a knit sweater or cable", "one who leaps", "JUMP"),
    "DRIER": ("a laundry appliance", "less wet", "DRY"),
    "FLATTER": ("to praise insincerely", "more level or even", "FLAT"),
    "LONGER": ("greater in length or duration", "one who yearns deeply", "LONG"),
    "LIVER": ("a vital abdominal organ", "one who is alive", "LIVE"),
    "RIVER": ("a flowing waterway", "one who splits or cleaves", "RIVE"),
    "PEPPER": ("a spicy seasoning", "one who adds energy or pep", "PEP"),
    "BUTTER": ("a dairy spread", "a goat or ram that butts", "BUTT"),
    "SHUTTER": ("a window cover or camera blade", "one who closes things", "SHUT"),
    "STALKER": ("one who follows stealthily", "a farmer harvesting corn stems", "STALK"),
    "CONDUCTOR": ("an orchestra leader", "a metal wire carrying current", "CONDUCT"),
    "ELEVATOR": ("a vertical lift", "one who raises spirits", "ELEVATE"),
    "TRACTOR": ("a farm hauling machine", "something that draws or pulls", "TRACT"),
    "SPEAKER": ("an audio loudspeaker", "one who addresses an audience", "SPEAK"),
    "READER": ("a textbook anthology", "one who reads", "READ"),
    "LETTER": ("an alphabet character", "one who rents out a flat", "LET"),
    "MATTER": ("physical substance", "one who weaves mats", "MAT"),
    "BETTER": ("higher in quality", "one who places wagers", "BET"),
    "CHOPPER": ("a helicopter", "one who splits firewood", "CHOP"),
    "CLIPPER": ("a fast sailing ship", "a grooming trimmer", "CLIP"),
    "DUMPER": ("a tipping truck", "one who unloads", "DUMP"),
    "FEEDER": ("a backyard bird tray", "a tributary stream", "FEED"),
    "FLOATER": ("a speck in vision", "a parade platform", "FLOAT"),
    "GRINDER": ("a deli hero sandwich", "a coffee mill", "GRIND"),
    "HAMPER": ("a laundry basket", "to impede progress", "HAMP"),
    "HOLDER": ("a protective sleeve", "one who grips", "HOLD"),
    "HOPPER": ("a funnel-shaped bin", "a jumping insect", "HOP"),
    "KEEPER": ("a soccer goal guard", "something worth saving", "KEEP"),
    "MARKER": ("a felt-tip pen", "a roadside monument", "MARK"),
    "MIXER": ("a social get-together", "a kitchen whisking appliance", "MIX"),
    "MOWER": ("a lawn-cutting machine", "one who trims grass", "MOW"),
    "POINTER": ("a helpful tip", "a hunting dog breed", "POINT"),
    "PORTER": ("a dark malty beer", "a baggage carrier", "PORT"),
    "POSTER": ("a wall print", "one who sends mail or comments online", "POST"),
    "PRINTER": ("an office page machine", "a newspaper press operator", "PRINT"),
    "ROCKER": ("a curved-runner chair", "a loud electric guitarist", "ROCK"),
    "ROLLER": ("a paint cylinder", "a long ocean swell", "ROLL"),
    "RUNNER": ("a narrow hallway rug", "a marathon athlete", "RUN"),
    "SERVER": ("a network computer", "a dining room waiter", "SERVE"),
    "SETTER": ("an Irish hunting dog", "one who arranges type", "SET"),
    "SINKER": ("a fishing line weight", "a sharply dipping pitch", "SINK"),
    "SLEEPER": ("a surprise hit movie", "a railroad crosstie", "SLEEP"),
    "SMOKER": ("a barbecue pit", "a train car for cigars", "SMOKE"),
    "SPINNER": ("a fidget toy", "a wool textile worker", "SPIN"),
    "STARTER": ("an appetizer course", "an engine ignition motor", "START"),
    "STEAMER": ("a soft-shell clam", "an ocean-going ship", "STEAM"),
    "STICKER": ("an adhesive decal", "a thorny plant burr", "STICK"),
    "STINGER": ("a wasp's barb", "a sharp mint cocktail", "STING"),
    "STOPPER": ("a bottle cork", "a hockey goalie", "STOP"),
    "STRIKER": ("a soccer forward", "a picketing worker", "STRIKE"),
    "SWEEPER": ("a curling teammate", "a street-cleaning truck", "SWEEP"),
    "TEASER": ("a brief film preview", "one who jokes playfully", "TEASE"),
    "TOASTER": ("a bread-browning appliance", "one who raises a celebratory glass", "TOAST"),
    "TRACKER": ("a fitness wristband", "a wilderness trail scout", "TRACK"),
    "TRAILER": ("a movie preview", "a towed living quarters", "TRAIL"),
    "TRAINER": ("a British athletic shoe", "a gym fitness coach", "TRAIN"),
    "TUMBLER": ("a heavy drinking glass", "a circus acrobat", "TUMBLE"),
    "TWISTER": ("a prairie tornado", "a party floor game", "TWIST"),
    "WALKER": ("a mobility support frame", "a pedestrian", "WALK"),
    "WASHER": ("a flat metal bolt ring", "a laundry machine", "WASH"),
    "WIPER": ("a windshield blade", "one who dries dishes", "WIPE"),
}

_AGENTIVE_STEMS: frozenset[str] = frozenset(
    {
        "ACT", "BAKE", "BANK", "BARK", "BAT", "BEAR", "BEAT", "BEND", "BET",
        "BIND", "BLINK", "BLOCK", "BLOW", "BOOK", "BUMP", "BURN", "BUY", "CALL",
        "CAMP", "CARRY", "CART", "CAST", "CATCH", "CHEAT", "CHECK", "CHEER",
        "CHOP", "CLAP", "CLEAN", "CLIMB", "CLIP", "CLOCK", "COOK", "COOL",
        "COUNT", "COVER", "CRACK", "CRAWL", "CROSS", "CRY", "CUT", "DANCE",
        "DEAL", "DIG", "DIVE", "DODGE", "DRAW", "DREAM", "DRESS", "DRILL",
        "DRINK", "DRIVE", "DROP", "DRUM", "DRY", "DUMP", "DUST", "EAT", "EDIT",
        "FARM", "FAST", "FEAR", "FEED", "FEEL", "FIGHT", "FILL", "FILM",
        "FILTER", "FIND", "FISH", "FIX", "FLAT", "FLIP", "FLOAT", "FLOW", "FLY",
        "FOLD", "FORM", "FRAME", "FRY", "GARDEN", "GATHER", "GIVE", "GLIDE",
        "GRAB", "GRADE", "GRIND", "GRIN", "GRIP", "GROW", "GUARD", "GUESS",
        "HACK", "HAMMER", "HAND", "HANG", "HEAL", "HEAR", "HEAT", "HELP",
        "HIDE", "HIKE", "HINT", "HIT", "HOLD", "HOOK", "HOP", "HUNT", "IRON",
        "JAM", "JOG", "JOIN", "JOKE", "JUDGE", "JUMP", "KEEP", "KICK", "KILL",
        "KISS", "KNIT", "KNOCK", "KNOT", "LAND", "LAUGH", "LEAD", "LEAK",
        "LEAN", "LEAP", "LEARN", "LEND", "LET", "LICK", "LIFT", "LIGHT", "LINE",
        "LINK", "LIST", "LIVE", "LOAD", "LOCK", "LONG", "LOOK", "LOOM", "LOOP",
        "LOSE", "LOVE", "MAKE", "MARCH", "MARK", "MASK", "MATCH", "MEND",
        "MINE", "MINT", "MISS", "MIX", "MOLD", "MOP", "MOUNT", "MOW", "NAIL",
        "NAME", "NAP", "NET", "NICK", "NOD", "NOTE", "OPEN", "ORDER", "PACK",
        "PAD", "PAGE", "PAINT", "PAN", "PARK", "PART", "PASS", "PATCH", "PAY",
        "PEEL", "PEEP", "PEP", "PERCH", "PICK", "PILE", "PIN", "PITCH", "PLAN",
        "PLANT", "PLAY", "PLOT", "PLOW", "PLUG", "POINT", "POKE", "POLISH",
        "POP", "PORT", "POSE", "POST", "POUND", "POUR", "PRESS", "PRINT",
        "PULL", "PUMP", "PUNCH", "PUSH", "PUT", "RACE", "RACK", "RAID", "RAIN",
        "RAKE", "RANGE", "RANK", "RATE", "READ", "REAP", "REAR", "RECORD",
        "REEL", "RENT", "REPAIR", "REPORT", "REST", "RIDE", "RING", "RIP",
        "RISE", "ROAM", "ROAR", "ROAST", "ROB", "ROCK", "ROLL", "ROOT", "ROPE",
        "ROW", "RUB", "RULE", "RUN", "RUSH", "SAIL", "SAVE", "SAW", "SCAN",
        "SCOOP", "SCORE", "SCRAP", "SCRAPE", "SCREEN", "SEAL", "SEARCH", "SEAT",
        "SELL", "SEND", "SERVE", "SET", "SHADE", "SHAKE", "SHAPE", "SHARE",
        "SHAVE", "SHED", "SHIFT", "SHINE", "SHIP", "SHOCK", "SHOOT", "SHOP",
        "SHOW", "SHUT", "SIGN", "SING", "SINK", "SIT", "SKATE", "SKETCH",
        "SKIP", "SLAM", "SLAP", "SLEEP", "SLICE", "SLIDE", "SLIP", "SMACK",
        "SMILE", "SMOKE", "SNAP", "SNIFF", "SOAK", "SOLVE", "SORT", "SOUND",
        "SPARE", "SPARK", "SPEAK", "SPELL", "SPEND", "SPIN", "SPIT", "SPLIT",
        "SPOIL", "SPORT", "SPOT", "SPRAY", "SPREAD", "SPRING", "SPRINT", "SPUR",
        "SPY", "STACK", "STAGE", "STAMP", "STAND", "STAR", "START", "STAY",
        "STEAM", "STEER", "STEP", "STICK", "STING", "STIR", "STOCK", "STOP",
        "STORE", "STORM", "STRAIN", "STRIKE", "STRING", "STRIP", "STROKE",
        "STUDY", "STUFF", "STUMP", "SURF", "SWALLOW", "SWAP", "SWEAR", "SWEEP",
        "SWELL", "SWIM", "SWING", "SWITCH", "TACK", "TAG", "TAIL", "TAKE",
        "TALK", "TAME", "TAP", "TAPE", "TASTE", "TEACH", "TEAR", "TEASE",
        "TEND", "TEST", "THINK", "THROW", "TICK", "TIDE", "TIE", "TILL", "TILT",
        "TIME", "TIP", "TOAST", "TOLL", "TOP", "TOSS", "TOUCH", "TOUR", "TOW",
        "TRACE", "TRACK", "TRADE", "TRAIL", "TRAIN", "TRAP", "TRAVEL", "TREAD",
        "TREAT", "TRICK", "TRIM", "TRIP", "TROLL", "TROT", "TRUST", "TRY",
        "TUCK", "TUG", "TUMBLE", "TUNE", "TURN", "TWIST", "TYPE", "USHER",
        "VIEW", "VISIT", "VOICE", "VOTE", "WADE", "WAG", "WAIT", "WAKE",
        "WALK", "WANDER", "WARD", "WARM", "WARN", "WASH", "WASTE", "WATCH",
        "WATER", "WAVE", "WAX", "WEAR", "WEAVE", "WEEP", "WEIGH", "WELD",
        "WHIP", "WHISTLE", "WIN", "WIND", "WING", "WINK", "WIPE", "WIRE",
        "WISH", "WITNESS", "WONDER", "WORK", "WRAP", "WRECK", "WRESTLE",
        "WRITE", "YAWN", "YELL", "YIELD",
    }
)

# Capitonyms: spelling unchanged, capitalization flips meaning/pronunciation.
_CAPITONYMS: dict[str, tuple[str, str]] = {
    "POLISH": ("polish: to make glossy by rubbing", "Polish: from Warsaw or Krakow"),
    "AUGUST": ("august: dignified and majestic", "August: eighth calendar month"),
    "MARCH": ("march: walk in military formation", "March: third calendar month"),
    "MAY": ("may: express possibility", "May: fifth calendar month"),
    "MOBILE": ("mobile: able to move freely", "Mobile: Alabama port city"),
    "TURKEY": ("turkey: large Thanksgiving bird", "Turkey: transcontinental nation"),
    "CHINA": ("china: fine porcelain tableware", "China: East Asian country"),
    "READING": ("reading: perusing a book", "Reading: Pennsylvania or Berkshire town"),
    "LIMA": ("lima: pale green bean", "Lima: Peru's coastal capital"),
    "NICE": ("nice: pleasant and kind", "Nice: French Riviera city"),
    "JOB": ("job: paid employment", "Job: biblical figure of patience"),
    "HERB": ("herb: culinary seasoning plant", "Herb: short for Herbert"),
    "FRANK": ("frank: candid and direct", "Frank: medieval Germanic people or name"),
    "GENE": ("gene: unit of heredity", "Gene: short for Eugene"),
    "DEAN": ("dean: university faculty head", "Dean: given name"),
    "HAMLET": ("hamlet: tiny rural village", "Hamlet: Shakespeare's Danish prince"),
    "MARS": ("mars: damages or spoils", "Mars: the red planet or Roman war god"),
    "EARTH": ("earth: dark garden soil", "Earth: our home planet"),
    "TITANIC": ("titanic: enormous in scale", "Titanic: 1912 ocean liner"),
    "OLYMPIC": ("olympic: majestic or athletic", "Olympic: Washington peninsula or Games"),
    "CONCORD": ("concord: peaceful agreement", "Concord: New Hampshire capital or grape"),
    "PHOENIX": ("phoenix: mythical reborn bird", "Phoenix: Arizona state capital"),
    "MERCURY": ("mercury: liquid thermometer metal", "Mercury: innermost planet"),
    "SPARTAN": ("spartan: austere and frugal", "Spartan: ancient Greek warrior"),
    "STOIC": ("stoic: uncomplaining under hardship", "Stoic: follower of Zeno's philosophy"),
    "BOYCOTT": ("boycott: organized refusal to buy", "Boycott: Irish land agent Charles"),
    "DIESEL": ("diesel: compression-ignition fuel", "Diesel: inventor Rudolf"),
    "CARDIGAN": ("cardigan: buttoned knit sweater", "Cardigan: Welsh town or Earl"),
    "SANDWICH": ("sandwich: two-slice lunch", "Sandwich: Kent coastal town or Earl"),
    "ATLAS": ("atlas: bound book of maps", "Atlas: sky-holding Greek Titan"),
    "PANIC": ("panic: sudden overwhelming fear", "Panic: relating to the god Pan"),
    "JERSEY": ("jersey: knitted sports shirt", "Jersey: Channel Island or US state"),
    "PAISLEY": ("paisley: teardrop swirl pattern", "Paisley: Scottish textile town"),
    "CHEDDAR": ("cheddar: sharp yellow cheese", "Cheddar: Somerset gorge village"),
    "CHAMPAGNE": ("champagne: sparkling celebration wine", "Champagne: historic French region"),
    "JAVA": ("java: informal coffee or code", "Java: populous Indonesian island"),
    "MOCHA": ("mocha: coffee-chocolate flavor", "Mocha: historic Yemeni port"),
    "MANILA": ("manila: buff folder paper", "Manila: capital of the Philippines"),
    "ROMAN": ("roman: upright non-italic typeface", "Roman: citizen of ancient Rome"),
    "GOTHIC": ("gothic: pointed-arch architecture", "Gothic: East Germanic language"),
    "OHM": ("ohm: unit of electrical resistance", "Ohm: German physicist Georg"),
    "WATT": ("watt: unit of electrical power", "Watt: Scottish steam pioneer James"),
    "JOULE": ("joule: unit of energy", "Joule: English physicist James"),
    "HERTZ": ("hertz: unit of wave frequency", "Hertz: German physicist Heinrich"),
    "NEWTON": ("newton: unit of force", "Newton: gravity pioneer Isaac"),
    "KELVIN": ("kelvin: absolute temperature scale", "Kelvin: physicist Lord William Thomson"),
    "PASCAL": ("pascal: unit of pressure", "Pascal: French thinker Blaise"),
    "TESLA": ("tesla: unit of magnetic flux", "Tesla: electrical inventor Nikola"),
    "APRIL": ("april: spring's second month", "April: feminine given name"),
    "JUNE": ("june: summer's opening month", "June: feminine given name"),
    "ROMEO": ("romeo: ardent romantic suitor", "Romeo: Shakespeare's Montague"),
    "DELTA": ("delta: triangular river mouth", "Delta: fourth Greek letter"),
    "SIERRA": ("sierra: jagged mountain chain", "Sierra: NATO phonetic 'S'"),
    "TANGO": ("tango: dramatic Argentine dance", "Tango: NATO phonetic 'T'"),
    "ZULU": ("zulu: midnight Greenwich time code", "Zulu: southern African nation and language"),
}

# Multilingual false friends (EN <-> DE/SL/ES/PL).
# Format: WORD -> (languages_tuple, sense_en, sense_foreign)
_FALSE_FRIENDS: dict[str, tuple[tuple[str, ...], str, str]] = {
    "GIFT": (("de",), "EN: a wrapped present", "DE: poison"),
    "RAT": (("de",), "EN: a city rodent", "DE: advice or council"),
    "ELF": (("de",), "EN: a woodland sprite", "DE: the number eleven"),
    "BAD": (("de",), "EN: naughty or spoiled", "DE: bath or spa town"),
    "KIND": (("de",), "EN: gentle or variety", "DE: child"),
    "FAST": (("de",), "EN: speedy", "DE: almost or nearly"),
    "MIST": (("de",), "EN: fine morning fog", "DE: dung or nonsense"),
    "BALD": (("de",), "EN: without hair", "DE: soon"),
    "HELL": (("de",), "EN: fiery underworld", "DE: bright or light-colored"),
    "HUT": (("de",), "EN: tiny cabin", "DE: hat"),
    "STARK": (("de",), "EN: bare and harsh", "DE: strong"),
    "WAR": (("de",), "EN: armed conflict", "DE: past tense 'was'"),
    "WAND": (("de",), "EN: magician's stick", "DE: wall"),
    "TAG": (("de",), "EN: label or playground game", "DE: day"),
    "ROCK": (("de",), "EN: granite or music style", "DE: skirt"),
    "ARM": (("de",), "EN: shoulder-to-wrist limb", "DE: poor"),
    "ROT": (("de",), "EN: decay", "DE: the color red"),
    "ART": (("de",), "EN: gallery craft", "DE: kind or manner"),
    "DOM": (("de", "pl", "sl"), "EN: informal Dominic or honorific", "DE: cathedral; PL/SL: house or home"),
    "SOL": (("es", "pl"), "EN: fifth musical note or Martian day", "ES: sun; PL: salt"),
    "PAN": (("es", "pl"), "EN: frying skillet", "ES: bread; PL: mister or gentleman"),
    "LAS": (("es", "pl"), "EN: musical syllables", "ES: feminine plural 'the'; PL: forest"),
    "SIN": (("es",), "EN: moral transgression", "ES: without"),
    "RED": (("es",), "EN: crimson color", "ES: net or network"),
    "PIE": (("es",), "EN: baked fruit pastry", "ES: foot"),
    "SON": (("es",), "EN: male offspring", "ES: sound or 'they are'"),
    "NOS": (("pl", "sl"), "EN: refusals in plural", "PL/SL: nose"),
    "LIST": (("pl", "sl"), "EN: itemized series", "PL: mailed letter; SL: leaf or letter"),
    "GRAD": (("de", "sl"), "EN: recent diploma holder", "DE: degree; SL: castle"),
    "POT": (("sl",), "EN: cooking kettle", "SL: path or sweat"),
    "DAN": (("sl",), "EN: martial-arts black-belt rank", "SL: day"),
    "KOT": (("pl", "sl"), "EN: camping bed homophone?", "PL: cat; SL: corner or angle"),
    "PIES": (("pl",), "EN: baked pastries", "PL: dog"),
    "MIRA": (("es", "sl"), "EN: variable star in Cetus", "ES: look!; SL: peace (genitive)"),
}

# Language-cue vocabulary for DE, SL, ES, PL answers in an English grid (G8 step 1).
_LANGUAGE_CUES: dict[str, tuple[tuple[str, ...], str]] = {
    "BROT": (("de",), "DE: bread"),
    "HAUS": (("de",), "DE: house"),
    "DER": (("de",), "DE: masculine 'the'"),
    "DIE": (("de",), "DE: feminine/plural 'the'"),
    "DAS": (("de",), "DE: neuter 'the'"),
    "UND": (("de",), "DE: 'and'"),
    "EINS": (("de",), "DE: one"),
    "ZWEI": (("de",), "DE: two"),
    "DREI": (("de",), "DE: three"),
    "JA": (("de", "sl"), "DE: 'yes'; SL: colloquial 'yes'"),
    "NEIN": (("de",), "DE: 'no'"),
    "DANKE": (("de",), "DE: thank you"),
    "BITTE": (("de",), "DE: please / you're welcome"),
    "WASSER": (("de",), "DE: water"),
    "NACHT": (("de",), "DE: night"),
    "SONNE": (("de",), "DE: sun"),
    "MOND": (("de",), "DE: moon"),
    "HERZ": (("de",), "DE: heart"),
    "STADT": (("de",), "DE: city"),
    "BUCH": (("de",), "DE: book"),
    "SALA": (("es", "pl", "sl"), "ES: living room/hall; PL/SL: hall"),
    "TAK": (("pl",), "PL: 'yes'"),
    "NIE": (("pl",), "PL: 'no'"),
    "LATO": (("pl",), "PL: summer"),
    "WODA": (("pl",), "PL: water"),
    "CHLEB": (("pl",), "PL: bread"),
    "NOC": (("pl", "sl"), "PL/SL: night"),
    "KOT": (("pl", "sl"), "PL: cat; SL: corner or angle"),
    "PIES": (("pl",), "PL: dog"),
    "DOM": (("de", "pl", "sl"), "PL/SL: home; DE: cathedral"),
    "LAS": (("es", "pl"), "PL: forest; ES: plural 'the'"),
    "SOL": (("es", "pl"), "ES: sun; PL: salt"),
    "PAN": (("es", "pl"), "ES: bread; PL: mister"),
    "AMIGO": (("es",), "ES: friend"),
    "CASA": (("es",), "ES: house"),
    "AGUA": (("es",), "ES: water"),
    "VIDA": (("es",), "ES: life"),
    "AMOR": (("es",), "ES: love"),
    "GATO": (("es",), "ES: cat"),
    "MESA": (("es",), "ES: table"),
    "VINO": (("es",), "ES: wine"),
    "LUNA": (("es", "sl"), "ES/SL: moon"),
    "NOCHE": (("es",), "ES: night"),
    "DIA": (("es",), "ES: day"),
    "UNO": (("es",), "ES: one"),
    "DOS": (("es",), "ES: two"),
    "TRES": (("es",), "ES: three"),
    "RANA": (("es",), "ES: frog"),
    "KRUH": (("sl",), "SL: bread"),
    "MESTO": (("sl",), "SL: city or town"),
    "VODA": (("sl",), "SL: water"),
    "MORJE": (("sl",), "SL: sea"),
    "GORA": (("sl",), "SL: mountain"),
    "ROKA": (("sl",), "SL: hand or arm"),
    "SONCE": (("sl",), "SL: sun"),
    "NEBO": (("sl",), "SL: sky"),
    "HISA": (("sl",), "SL: house"),
    "DAN": (("sl",), "SL: day"),
    "POT": (("sl",), "SL: path or trail"),
    "GRAD": (("sl", "de"), "SL: castle; DE: degree"),
}

# Structural lane eligibility banks
_SPOKEN_EQUIVALENTS: dict[str, str] = {
    "NOWAY": '"Not a chance!"',
    "ISEE": '"Ah, that makes sense"',
    "LETSGO": '"Time to head out!"',
    "OHNO": '"Say it isn\'t so!"',
    "OHMY": '"Goodness gracious!"',
    "UHOH": '"Trouble ahead!"',
    "AHA": '"Found it!"',
    "OOPS": '"My mistake!"',
    "ALAS": '"What a pity"',
    "BRAVO": '"Well done!"',
    "CHEERS": '"To your health!"',
    "HELLO": '"Good to see you!"',
    "GOODBYE": '"Until next time!"',
    "WELCOME": '"Come right in!"',
    "THANKS": '"Much appreciated!"',
    "PLEASE": '"Be so kind"',
    "SORRY": '"My apologies"',
    "MAYBE": '"Hard to say"',
    "OKAY": '"Sounds good to me"',
    "NOPE": '"Not on your life"',
    "WHOA": '"Hold everything!"',
    "PARDON": '"Excuse me?"',
    "HOLDON": '"Wait just a second!"',
    "WAITUP": '"Slow down for me!"',
    "COMEON": '"Let\'s get moving!"',
    "MYBAD": '"That one\'s on me"',
    "GOTCHA": '"Caught you!"',
    "DARN": '"Oh, bother!"',
    "RATS": '"Foiled again!"',
    "INDEED": '"Quite so"',
    "PERHAPS": '"It\'s possible"',
    "SEEYA": '"Catch you later!"',
    "DEAL": '"You have a bargain"',
    "GOAHEAD": '"Be my guest"',
    "OHWELL": '"Such is life"',
    "LOOKOUT": '"Watch your step!"',
    "IDK": '"Beats me"',
    "OMG": '"Unbelievable!"',
    "BRB": '"Give me a minute"',
}

_NONVERBAL_EXPRESSIONS: dict[str, str] = {
    "SIGH": "sound of weary relief",
    "GASP": "sharp intake of breath",
    "GULP": "nervous swallow",
    "GROAN": "low sound of dismay",
    "MOAN": "weary plaintive sound",
    "SNORE": "noisy sleep breathing",
    "YAWN": "sleepy wide-mouth stretch",
    "SNIFF": "quick nasal inhale",
    "SNEEZE": "sudden achoo reflex",
    "COUGH": "throat-clearing bark",
    "HICCUP": "involuntary diaphragm spasm",
    "SHIVER": "cold involuntary tremble",
    "SHRUG": "silent shoulder lift",
    "WINK": "playful single-eye blink",
    "NOD": "silent gesture of agreement",
    "BLINK": "brief eyelid flutter",
    "FROWN": "displeased brow furrow",
    "SMILE": "warm upturned expression",
    "GRIN": "broad toothy smile",
    "SMIRK": "self-satisfied half-smile",
    "SCOWL": "angry brow glare",
    "GLARE": "fierce unbroken stare",
    "CLAP": "sharp palms-together applause",
    "BOO": "crowd sound of disapproval",
    "HISS": "snake's sharp sibilant sound",
    "HUM": "soft closed-mouth tune",
    "BUZZ": "bee's steady wing drone",
    "CHIRP": "short songbird note",
    "MEOW": "cat's vocal request",
    "WOOF": "dog's deep greeting",
    "ROAR": "lion's thunderous cry",
    "GROWL": "low warning rumble",
    "HOWL": "wolf's long night cry",
    "PURR": "contented feline rumble",
    "QUACK": "pond duck's call",
    "TWEET": "high sparrow sound",
    "SPLASH": "water impact sound",
    "CRASH": "loud shattering impact",
    "BANG": "sharp explosive report",
    "THUD": "heavy dull landing sound",
    "CLANG": "metallic bell-like strike",
    "DING": "elevator arrival chime",
    "BEEP": "short electronic tone",
    "HONK": "car horn warning",
    "WHOOSH": "fast air-rush sound",
    "CREAK": "old wooden floor sound",
    "SQUEAK": "tiny hinge or mouse sound",
    "FIZZ": "carbonated bubble hiss",
    "SIZZLE": "hot frying-pan sound",
    "AHEM": "polite throat-clearing",
    "PSST": "whispered attention getter",
    "SHH": "finger-to-lips hush",
    "BRR": "shivering winter reaction",
    "PHEW": "breath of narrow escape",
    "WHEW": "relief after effort",
    "OUCH": "sudden pain reaction",
    "CHUCKLE": "quiet suppressed laugh",
    "GIGGLE": "light bubbling laugh",
    "APPLAUSE": "clapping ovation",
    "CRICKETS": "awkward nighttime silence",
    "DRUMROLL": "suspenseful snare buildup",
    "TADA": "theatrical reveal flourish",
}

_METALINGUISTIC_ABBREVS: dict[str, str] = {
    "ASAP": "soon as possible",
    "ETC": "and the rest",
    "EST": "Eastern Standard Time",
    "PST": "Pacific Standard Time",
    "CST": "Central Standard Time",
    "MST": "Mountain Standard Time",
    "UTC": "Coordinated Universal Time",
    "GMT": "Greenwich Mean Time",
    "USA": "United States of America",
    "NATO": "North Atlantic Treaty Organization",
    "NASA": "National Aeronautics and Space Administration",
    "FBI": "Federal Bureau of Investigation",
    "CIA": "Central Intelligence Agency",
    "EPA": "Environmental Protection Agency",
    "FDA": "Food and Drug Administration",
    "CDC": "Centers for Disease Control",
    "IRS": "Internal Revenue Service",
    "ATM": "automated teller machine",
    "PIN": "personal identification number",
    "SIM": "subscriber identity module",
    "CPU": "central processing unit",
    "GPU": "graphics processing unit",
    "RAM": "random-access memory",
    "ROM": "read-only memory",
    "USB": "universal serial bus",
    "URL": "uniform resource locator",
    "HTML": "hypertext markup language",
    "HTTP": "hypertext transfer protocol",
    "JSON": "JavaScript Object Notation",
    "PDF": "portable document format",
    "FAQ": "frequently asked questions",
    "DIY": "do it yourself",
    "BYOB": "bring your own bottle",
    "RSVP": "please reply (French)",
    "FYI": "for your information",
    "IMO": "in my opinion",
    "TBH": "to be honest",
    "ETA": "estimated time of arrival",
    "TBA": "to be announced",
    "TBD": "to be determined",
    "MIA": "missing in action",
    "AWOL": "absent without leave",
    "VIP": "very important person",
    "CEO": "chief executive officer",
    "CFO": "chief financial officer",
    "CTO": "chief technology officer",
    "MVP": "most valuable player",
    "DNA": "deoxyribonucleic acid",
    "RNA": "ribonucleic acid",
    "MRI": "magnetic resonance imaging",
    "EKG": "electrocardiogram",
    "ICU": "intensive care unit",
    "PHD": "doctor of philosophy",
    "MBA": "master of business administration",
    "CPA": "certified public accountant",
    "DVD": "digital versatile disc",
    "RPM": "revolutions per minute",
    "MPH": "miles per hour",
    "MPG": "miles per gallon",
    "PSI": "pounds per square inch",
    "BTU": "British thermal unit",
    "LBS": "pounds in weight",
    "JAN": "January",
    "FEB": "February",
    "MAR": "March",
    "APR": "April",
    "AUG": "August",
    "SEP": "September",
    "OCT": "October",
    "NOV": "November",
    "DEC": "December",
    "MON": "Monday",
    "TUE": "Tuesday",
    "WED": "Wednesday",
    "THU": "Thursday",
    "FRI": "Friday",
    "SAT": "Saturday",
    "SUN": "Sunday",
    "NNE": "north-northeast",
    "NNW": "north-northwest",
    "SSE": "south-southeast",
    "SSW": "south-southwest",
    "ENE": "east-northeast",
    "ESE": "east-southeast",
    "WNW": "west-northwest",
    "WSW": "west-southwest",
    "AVG": "average",
    "MIN": "minimum",
    "MAX": "maximum",
    "MISC": "miscellaneous",
    "ANON": "anonymous",
    "AKA": "also known as",
    "ETAL": "and others",
    "IBID": "in the same place",
    "ATTN": "attention",
    "DEPT": "department",
    "GOV": "governor or government",
    "SEN": "senator",
    "REP": "representative",
    "PRES": "president",
    "GEN": "general",
    "COL": "colonel",
    "CAPT": "captain",
    "SGT": "sergeant",
    "AVE": "avenue",
    "BLVD": "boulevard",
    "RTE": "route",
    "APT": "apartment",
    "CORP": "corporation",
    "INC": "incorporated",
    "LTD": "limited",
    "LLC": "limited liability company",
    "ASSN": "association",
    "NATL": "national",
    "ESPN": "sports broadcast network",
    "HBO": "Home Box Office",
    "PBS": "Public Broadcasting Service",
    "NPR": "National Public Radio",
    "BBC": "British Broadcasting Corporation",
    "CNN": "Cable News Network",
    "ISBN": "international standard book number",
    "GDP": "gross domestic product",
    "GNP": "gross national product",
    "CPI": "consumer price index",
    "IPO": "initial public offering",
    "ROI": "return on investment",
    "PTO": "paid time off",
    "WFH": "work from home",
    "IOS": "Apple mobile operating system",
    "DOS": "disk operating system",
}

_ROMAN_NUMERAL_RE = re.compile(r"^(?=[IVXLCDM]{3,6}$)M{0,3}(CM|CD|D?C{0,3})(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")
_ROMAN_REAL_WORDS: frozenset[str] = frozenset({"MIX", "DIM", "LID", "MID", "CIVIL", "LIVID", "VIVID", "MIMIC"})

_FILL_BLANK_ANCHORS: frozenset[str] = frozenset(
    {
        "ACE", "ACT", "AGE", "AIR", "ALL", "ARM", "ART", "ASH", "BACK", "BAD",
        "BAG", "BALL", "BAND", "BANK", "BAR", "BASE", "BEANS", "BEAR", "BEAT",
        "BED", "BELL", "BELT", "BEST", "BET", "BIG", "BIRD", "BIT", "BLACK",
        "BLANK", "BLIND", "BLOCK", "BLOOD", "BLOW", "BLUE", "BOARD", "BOAT",
        "BODY", "BONE", "BOOK", "BOOT", "BORN", "BOX", "BRAIN", "BREAK",
        "BREATH", "BRICK", "BRIDGE", "BRIGHT", "BROKE", "BROWN", "BRUSH",
        "BUCK", "BURN", "CALL", "CAMP", "CAN", "CAP", "CARD", "CARE", "CASE",
        "CAT", "CHAIN", "CHANCE", "CHANGE", "CHECK", "CHEST", "CHILD", "CHIP",
        "CLEAN", "CLEAR", "CLOCK", "CLOSE", "CLOUD", "CLUB", "COAT", "CODE",
        "COLD", "COLOR", "COME", "COOL", "CORNER", "COST", "COUNT", "COURT",
        "COVER", "CRACK", "CRASH", "CREAM", "CREDIT", "CROSS", "CROWD", "CROWN",
        "CRY", "CUP", "CUT", "DANCE", "DARK", "DATE", "DAY", "DEAD", "DEAL",
        "DEEP", "DESK", "DIRT", "DISH", "DOG", "DOLLAR", "DOOR", "DOT", "DOUBLE",
        "DOWN", "DRAW", "DREAM", "DRESS", "DRINK", "DRIVE", "DROP", "DRUM",
        "DRY", "DUCK", "DUST", "DUTY", "EAR", "EARTH", "EASY", "EDGE", "EGG",
        "END", "EVEN", "EVER", "EYE", "FACE", "FACT", "FAIR", "FALL", "FAME",
        "FAN", "FAR", "FAST", "FAULT", "FEAR", "FEET", "FIELD", "FIGHT",
        "FIGURE", "FILL", "FILM", "FIND", "FINE", "FINGER", "FIRE", "FIRST",
        "FISH", "FIT", "FIVE", "FIX", "FLAG", "FLAME", "FLASH", "FLAT",
        "FLIGHT", "FLOOR", "FLOWER", "FLY", "FOLD", "FOOD", "FOOL", "FOOT",
        "FORCE", "FORM", "FORT", "FOUR", "FREE", "FRIEND", "FRONT", "FULL",
        "FUN", "GAME", "GARDEN", "GATE", "GEAR", "GIFT", "GIRL", "GLASS",
        "GOLD", "GOOD", "GRACE", "GRADE", "GRAND", "GRASS", "GRAVE", "GRAY",
        "GREAT", "GREEN", "GROUND", "GROUP", "GUARD", "GUESS", "GUN", "HAIR",
        "HALF", "HALL", "HAND", "HARD", "HAT", "HEAD", "HEART", "HEAT",
        "HEAVY", "HELL", "HELP", "HIGH", "HILL", "HIT", "HOLD", "HOLE", "HOME",
        "HONEST", "HONOR", "HOOK", "HOPE", "HORN", "HORSE", "HOT", "HOUR",
        "HOUSE", "ICE", "IDEA", "IRON", "JACK", "JAIL", "JAM", "JOB", "JOKE",
        "JUDGE", "JUMP", "JUST", "KEEP", "KEY", "KICK", "KID", "KILL", "KIND",
        "KING", "KISS", "KNEE", "KNIFE", "KNOCK", "KNOT", "KNOW", "LACE",
        "LADY", "LAKE", "LAND", "LAST", "LATE", "LAUGH", "LAW", "LAY", "LEAD",
        "LEAF", "LEAN", "LEARN", "LEAST", "LEAVE", "LEFT", "LEG", "LESS",
        "LETTER", "LEVEL", "LIE", "LIFE", "LIFT", "LIGHT", "LIKE", "LIMIT",
        "LINE", "LINK", "LIP", "LIST", "LITTLE", "LIVE", "LOAD", "LOCK", "LONG",
        "LOOK", "LOOSE", "LORD", "LOSE", "LOSS", "LOST", "LOT", "LOUD", "LOVE",
        "LOW", "LUCK", "LUNCH", "MAD", "MAGIC", "MAIL", "MAIN", "MAKE", "MAN",
        "MAP", "MARK", "MARKET", "MARRY", "MASK", "MASS", "MASTER", "MATCH",
        "MATTER", "MAY", "MEAN", "MEAT", "MEET", "MEMORY", "MEN", "MESS",
        "MIDDLE", "MIGHT", "MILE", "MILK", "MIND", "MINE", "MINOR", "MINUTE",
        "MIRROR", "MISS", "MIX", "MODEL", "MONEY", "MONTH", "MOOD", "MOON",
        "MORE", "MORNING", "MOST", "MOTHER", "MOTOR", "MOUNTAIN", "MOUSE",
        "MOUTH", "MOVE", "MOVIE", "MUCH", "MUD", "MUSIC", "NAME", "NEAR",
        "NECK", "NEED", "NERVE", "NEST", "NET", "NEVER", "NEW", "NEWS", "NEXT",
        "NICE", "NIGHT", "NINE", "NOISE", "NONE", "NOON", "NORTH", "NOSE",
        "NOTE", "NOTHING", "NOW", "NUMBER", "NUT", "ODD", "OFF", "OFFICE",
        "OIL", "OLD", "ONCE", "ONE", "ONLY", "OPEN", "ORDER", "OTHER", "OUT",
        "OVER", "OWN", "PACK", "PAGE", "PAIN", "PAINT", "PAIR", "PALM", "PAN",
        "PAPER", "PARK", "PART", "PARTY", "PASS", "PAST", "PATH", "PAY",
        "PEACE", "PEAK", "PEN", "PENNY", "PEOPLE", "PERFECT", "PERSON", "PET",
        "PHONE", "PHOTO", "PICK", "PICTURE", "PIE", "PIECE", "PIG", "PILE",
        "PIN", "PINK", "PIPE", "PITCH", "PLACE", "PLAIN", "PLAN", "PLANE",
        "PLANT", "PLATE", "PLAY", "PLEASE", "PLENTY", "PLOT", "POCKET", "POINT",
        "POLE", "POOL", "POOR", "POP", "PORT", "POST", "POT", "POUND", "POWER",
        "PRESS", "PRICE", "PRIDE", "PRIME", "PRINT", "PRIZE", "PROOF", "PROUD",
        "PULL", "PUMP", "PUNCH", "PURE", "PUSH", "PUT", "QUARTER", "QUEEN",
        "QUICK", "QUIET", "QUIT", "RACE", "RADIO", "RAIN", "RAISE", "RANGE",
        "RANK", "RATE", "RAW", "REACH", "READ", "READY", "REAL", "REASON",
        "RECORD", "RED", "REST", "RICH", "RIDE", "RIGHT", "RING", "RISE",
        "RISK", "RIVER", "ROAD", "ROCK", "ROLE", "ROLL", "ROOF", "ROOM", "ROOT",
        "ROPE", "ROSE", "ROUGH", "ROUND", "ROUTE", "ROW", "ROYAL", "RUB",
        "RULE", "RUN", "RUSH", "SAFE", "SAIL", "SALE", "SALT", "SAME", "SAND",
        "SAVE", "SAY", "SCALE", "SCENE", "SCHOOL", "SCORE", "SCRATCH", "SCREEN",
        "SEA", "SEAL", "SEARCH", "SEASON", "SEAT", "SECOND", "SECRET", "SEE",
        "SEED", "SELF", "SELL", "SEND", "SENSE", "SERVE", "SET", "SEVEN",
        "SHADE", "SHADOW", "SHAKE", "SHAME", "SHAPE", "SHARE", "SHARP", "SHED",
        "SHEET", "SHELL", "SHIFT", "SHINE", "SHIP", "SHIRT", "SHOCK", "SHOE",
        "SHOOT", "SHOP", "SHORE", "SHORT", "SHOT", "SHOULDER", "SHOW", "SHOWER",
        "SHUT", "SICK", "SIDE", "SIGHT", "SIGN", "SILENT", "SILK", "SILVER",
        "SIMPLE", "SING", "SINGLE", "SINK", "SISTER", "SIT", "SIX", "SIZE",
        "SKIN", "SKY", "SLEEP", "SLICE", "SLIDE", "SLIP", "SLOW", "SMALL",
        "SMART", "SMELL", "SMILE", "SMOKE", "SNAP", "SNOW", "SOAP", "SOCK",
        "SOFT", "SOIL", "SOLID", "SOME", "SON", "SONG", "SOON", "SORRY", "SORT",
        "SOUL", "SOUND", "SOUP", "SOUTH", "SPACE", "SPARE", "SPEAK", "SPEED",
        "SPELL", "SPEND", "SPIN", "SPIRIT", "SPITE", "SPLIT", "SPOKE", "SPORT",
        "SPOT", "SPREAD", "SPRING", "SQUARE", "STAGE", "STAND", "STAR", "START",
        "STATE", "STAY", "STEAL", "STEAM", "STEEL", "STEP", "STICK", "STILL",
        "STING", "STOCK", "STOMACH", "STONE", "STOP", "STORE", "STORM", "STORY",
        "STRAIGHT", "STRANGE", "STREAM", "STREET", "STRIKE", "STRING",
        "STRONG", "STUDY", "STUFF", "STYLE", "SUGAR", "SUIT", "SUMMER", "SUN",
        "SUPER", "SURE", "SWEET", "SWIM", "SWING", "SWITCH", "TABLE", "TAIL",
        "TAKE", "TALE", "TALK", "TALL", "TANK", "TAP", "TAPE", "TARGET", "TASK",
        "TASTE", "TAX", "TEA", "TEACH", "TEAM", "TEAR", "TELL", "TEN", "TERM",
        "TEST", "TEXT", "THANK", "THICK", "THIN", "THING", "THINK", "THIRD",
        "THOUGHT", "THREAD", "THREE", "THROAT", "THROW", "THUMB", "TICK",
        "TICKET", "TIDE", "TIE", "TIGHT", "TILL", "TIME", "TIN", "TIP", "TIRE",
        "TITLE", "TOAST", "TODAY", "TOE", "TOGETHER", "TONE", "TONGUE", "TONIGHT",
        "TOOL", "TOOTH", "TOP", "TOTAL", "TOUCH", "TOUGH", "TOUR", "TOWER",
        "TOWN", "TRACK", "TRADE", "TRAIL", "TRAIN", "TRAP", "TRASH", "TRAVEL",
        "TREAT", "TREE", "TRICK", "TRIP", "TROUBLE", "TRUCK", "TRUE", "TRUST",
        "TRUTH", "TRY", "TUNE", "TURN", "TWICE", "TWIST", "TWO", "TYPE", "UNDER",
        "UNION", "UNIT", "UPSET", "USE", "VALUE", "VIEW", "VOICE", "WAIT",
        "WAKE", "WALK", "WALL", "WANT", "WAR", "WARM", "WARN", "WASH", "WASTE",
        "WATCH", "WATER", "WAVE", "WAX", "WAY", "WEAK", "WEAR", "WEATHER",
        "WEEK", "WEIGHT", "WELCOME", "WELL", "WEST", "WET", "WHEEL", "WHILE",
        "WHITE", "WHOLE", "WIDE", "WIFE", "WILD", "WILL", "WIN", "WIND",
        "WINDOW", "WINE", "WING", "WINTER", "WIRE", "WISE", "WISH", "WITCH",
        "WOLF", "WOMAN", "WONDER", "WOOD", "WOOL", "WORD", "WORK", "WORLD",
        "WORM", "WORRY", "WORSE", "WORST", "WORTH", "WOUND", "WRAP", "WRITE",
        "WRONG", "YARD", "YEAR", "YELLOW", "YESTERDAY", "YIELD", "YOUNG", "ZERO",
    }
)


def _letters_only(value: object) -> str:
    return re.sub(r"[^A-Z]", "", str(value).upper())


def normalize_languages(languages: Iterable[str] | None) -> tuple[str, ...]:
    """Normalize language names/codes; empty returns all G8 languages."""
    if not languages:
        return SUPPORTED_LANGUAGES
    normalized: list[str] = []
    for raw in languages:
        code = _LANGUAGE_ALIASES.get(str(raw).strip().casefold())
        if code and code not in normalized:
            normalized.append(code)
    return tuple(normalized)


def _normalize_wordlist(wordlist: Iterable[str] | None) -> frozenset[str]:
    if wordlist is None:
        return _COMMON_COMPOUND_WORDS
    return frozenset(
        cleaned
        for item in wordlist
        if len(cleaned := _letters_only(item)) >= 2
    )


def _find_compound_splits(answer: str, word_set: frozenset[str]) -> list[tuple[str, str]]:
    """Return non-trivial 2-word concatenation splits ``(left, right)``."""
    splits: list[tuple[str, str]] = []
    n = len(answer)
    if n < 4:
        return splits
    for idx in range(2, n - 1):
        left = answer[:idx]
        right = answer[idx:]
        if left not in word_set or right not in word_set:
            continue
        if right in _TRIVIAL_COMPOUND_SUFFIXES:
            continue
        if left in _TRIVIAL_COMPOUND_PREFIXES and len(left) <= 3:
            continue
        splits.append((left, right))
    # Prefer balanced splits (larger shorter part) deterministically.
    splits.sort(key=lambda pair: (-min(len(pair[0]), len(pair[1])), pair[0], pair[1]))
    return splits


def _find_hidden_carrier(answer: str, word_set: frozenset[str]) -> tuple[str, str] | None:
    """Return two distinct words ``(left, right)`` whose concatenation conceals ``answer``."""
    n = len(answer)
    if not (3 <= n <= 5):
        return None
    # Require at least one vowel and one consonant so unpronounceable strings stay excluded.
    vowels = set("AEIOUY")
    if not (set(answer) & vowels) or not (set(answer) - vowels):
        return None
    ordered_words = sorted(word_set, key=lambda w: (len(w), w))
    for split_at in range(1, n):
        head = answer[:split_at]
        tail = answer[split_at:]
        left_match = next(
            (w for w in ordered_words if len(w) > len(head) and w != answer and w.endswith(head)),
            None,
        )
        if left_match is None:
            continue
        right_match = next(
            (w for w in ordered_words if len(w) > len(tail) and w != answer and w != left_match and w.startswith(tail)),
            None,
        )
        if right_match is not None:
            return (left_match, right_match)
    return None


def _find_dynamic_agentive(answer: str, custom_wordlist: frozenset[str] | None) -> tuple[str, str, str] | None:
    """Pattern-check ``-ER`` / ``-OR`` words against valid verb/action stems."""
    if len(answer) < 5 or not answer.endswith(("ER", "OR")):
        return None
    if answer.endswith("IER"):
        return None
    stems = _AGENTIVE_STEMS if custom_wordlist is None else (_AGENTIVE_STEMS | custom_wordlist)
    base = answer[:-2]
    candidates = [base, f"{base}E"]
    if len(base) >= 3 and base[-1] == base[-2]:
        candidates.append(base[:-1])
    for stem in candidates:
        if len(stem) >= 3 and stem in stems:
            return (
                f"conventional noun/sense of {answer}",
                f"something or someone that {stem.lower()}s",
                stem,
            )
    return None


def find_angles(
    answer: str,
    *,
    wordlist: Iterable[str] | None = None,
    extra_senses: Mapping[str, Sequence[str]] | None = None,
    languages: Iterable[str] = (),
) -> tuple[ClueAngle, ...]:
    """Deterministically discover wordplay and structural angles for ``answer``.

    Parameters
    ----------
    answer:
        Crossword answer text (letters extracted and uppercased).
    wordlist:
        Optional custom word list used for compound splits and hidden-word
        carriers. Defaults to the built-in common English word set.
    extra_senses:
        Optional mapping of ``ANSWER -> (sense_a, sense_b, ...)`` (e.g. an
        OEWN or local sense pack).
    languages:
        Optional active solver languages among ``("de", "sl", "es", "pl")``.
        Empty tuple (default) enables all four supported G8 languages; passing
        ``("en",)`` disables foreign-language cues and false friends.
    """
    cleaned = _letters_only(answer)
    if len(cleaned) < 2:
        return ()

    angles: list[ClueAngle] = []
    active_langs = normalize_languages(languages)
    foreign_langs = tuple(lang for lang in active_langs if lang in SUPPORTED_LANGUAGES)

    # 1. Extra senses / expanded homograph & polyseme inventory
    custom_senses: tuple[str, ...] = ()
    if extra_senses:
        for key, raw_senses in extra_senses.items():
            if _letters_only(key) == cleaned:
                filtered = tuple(str(s).strip() for s in raw_senses if str(s).strip())
                if len(filtered) >= 2:
                    custom_senses = filtered[:3]
                break

    if cleaned in _BASE_SENSE_INDEX:
        sense_a, sense_b = _BASE_SENSE_INDEX[cleaned]
        angles.append(
            ClueAngle(
                kind="polyseme",
                pivot=cleaned,
                senses_or_parts=(sense_a, sense_b),
                witness=f"sense-inventory:{CURATED_SENSE_SOURCE_ID}",
                prompt_hint=(
                    f"Pivot between two senses of {cleaned}: "
                    f"({sense_a}) vs. ({sense_b})."
                ),
                allowed_lanes=("pun", "oblique-definition"),
            )
        )
    elif cleaned in EXPANDED_SENSE_INDEX:
        sense_a, sense_b = EXPANDED_SENSE_INDEX[cleaned]
        angles.append(
            ClueAngle(
                kind="polyseme",
                pivot=cleaned,
                senses_or_parts=(sense_a, sense_b),
                witness=f"sense-inventory:{EXPANDED_SENSE_SOURCE_ID}",
                prompt_hint=(
                    f"Pivot between two senses of {cleaned}: "
                    f"({sense_a}) vs. ({sense_b})."
                ),
                allowed_lanes=("pun", "oblique-definition"),
            )
        )
    elif custom_senses:
        angles.append(
            ClueAngle(
                kind="polyseme",
                pivot=cleaned,
                senses_or_parts=custom_senses,
                witness="extra-senses",
                prompt_hint=(
                    f"Pivot between senses of {cleaned}: "
                    + " vs. ".join(f"({s})" for s in custom_senses[:2])
                    + "."
                ),
                allowed_lanes=("pun", "oblique-definition"),
            )
        )

    # 2. Compound splits & reparses
    word_set = _normalize_wordlist(wordlist)
    custom_wordlist = None if wordlist is None else word_set
    for left, right in _find_compound_splits(cleaned, word_set)[:2]:
        angles.append(
            ClueAngle(
                kind="compound-split",
                pivot=cleaned,
                senses_or_parts=(left, right),
                witness=f"compound-split:{left}+{right}",
                prompt_hint=(
                    f"Reparse {cleaned} humorously as '{left.lower()} {right.lower()}' "
                    f"and clue that literal combination with a '?'."
                ),
                allowed_lanes=("pun", "oblique-definition"),
            )
        )

    # 3. -ER / -OR agentive & comparative double readings
    agentive = _AGENTIVE_ER_READINGS.get(cleaned) or _find_dynamic_agentive(cleaned, custom_wordlist)
    if agentive is not None:
        sense_lex, sense_lit, stem = agentive
        suffix = cleaned[-2:]
        angles.append(
            ClueAngle(
                kind="agentive-er",
                pivot=cleaned,
                senses_or_parts=(sense_lex, sense_lit),
                witness=f"agentive-er:{stem}+{suffix}",
                prompt_hint=(
                    f"Read {cleaned} literally via '{stem.lower()} + -{suffix.lower()}' "
                    f"({sense_lit}) as a '?' clue."
                ),
                allowed_lanes=("pun", "oblique-definition"),
            )
        )

    # 4a. Capitonyms
    if cleaned in _CAPITONYMS:
        lower_sense, cap_sense = _CAPITONYMS[cleaned]
        angles.append(
            ClueAngle(
                kind="capitonym",
                pivot=cleaned,
                senses_or_parts=(lower_sense, cap_sense),
                witness=f"capitonym:{cleaned.lower()}/{cleaned.title()}",
                prompt_hint=(
                    f"Play on capitalization of {cleaned}: {lower_sense} vs. {cap_sense}."
                ),
                allowed_lanes=("pun", "oblique-definition"),
            )
        )

    # 4b. Multilingual false friends & language cues (G8 steps 1-2)
    if foreign_langs and cleaned in _FALSE_FRIENDS:
        ff_langs, sense_en, sense_foreign = _FALSE_FRIENDS[cleaned]
        matched_langs = tuple(lang for lang in ff_langs if lang in foreign_langs)
        if matched_langs:
            lang_tag = "/".join(lang.upper() for lang in matched_langs)
            angles.append(
                ClueAngle(
                    kind="false-friend",
                    pivot=cleaned,
                    senses_or_parts=(sense_en, sense_foreign),
                    witness=f"false-friend:EN/{lang_tag}",
                    prompt_hint=(
                        f"Bridge English ({sense_en}) and {lang_tag} ({sense_foreign}) "
                        f"for a bilingual '?' twist or language cue."
                    ),
                    allowed_lanes=("pun", "language-cue", "oblique-definition"),
                )
            )

    if foreign_langs and cleaned in _LANGUAGE_CUES:
        cue_langs, gloss = _LANGUAGE_CUES[cleaned]
        matched_langs = tuple(lang for lang in cue_langs if lang in foreign_langs)
        if matched_langs:
            primary = matched_langs[0]
            lang_name = _LANGUAGE_NAMES[primary]
            angles.append(
                ClueAngle(
                    kind="language-cue",
                    pivot=cleaned,
                    senses_or_parts=(lang_name, gloss),
                    witness=f"language-cue:{primary}",
                    prompt_hint=(
                        f"Clue {cleaned} cleanly using a {lang_name} language or city cue ({gloss})."
                    ),
                    allowed_lanes=("language-cue",),
                )
            )

    # 5. Hidden-word carrier & structural lane eligibility
    carrier = _find_hidden_carrier(cleaned, word_set)
    if carrier is not None:
        left_w, right_w = carrier
        phrase = f"{left_w.lower()} {right_w.lower()}"
        angles.append(
            ClueAngle(
                kind="hidden-word",
                pivot=cleaned,
                senses_or_parts=(phrase, f"{left_w}+{right_w}"),
                witness=f"hidden-carrier:{left_w}+{right_w}",
                prompt_hint=(
                    f'Conceal {cleaned} inside a quoted span such as "{phrase}" '
                    "beside a cue like 'hidden in' or 'inside'."
                ),
                allowed_lanes=("hidden-word", "oblique-definition"),
            )
        )

    if cleaned in _SPOKEN_EQUIVALENTS:
        sample = _SPOKEN_EQUIVALENTS[cleaned]
        angles.append(
            ClueAngle(
                kind="spoken-equivalent",
                pivot=cleaned,
                senses_or_parts=(sample,),
                witness="spoken-phrase",
                prompt_hint=(
                    f'Clue {cleaned} as a quoted spoken line (e.g. {sample}) '
                    "with a spoken-equivalent label."
                ),
                allowed_lanes=("spoken-equivalent",),
            )
        )

    if cleaned in _NONVERBAL_EXPRESSIONS:
        desc = _NONVERBAL_EXPRESSIONS[cleaned]
        angles.append(
            ClueAngle(
                kind="nonverbal-expression",
                pivot=cleaned,
                senses_or_parts=(desc,),
                witness="nonverbal-cue",
                prompt_hint=f"Clue {cleaned} inside square brackets as [{desc.capitalize()}].",
                allowed_lanes=("nonverbal-expression",),
            )
        )

    if cleaned in _METALINGUISTIC_ABBREVS:
        expansion = _METALINGUISTIC_ABBREVS[cleaned]
        angles.append(
            ClueAngle(
                kind="metalinguistic",
                pivot=cleaned,
                senses_or_parts=(expansion,),
                witness="abbreviation-inventory",
                prompt_hint=(
                    f"Clue {cleaned} as an abbreviation of '{expansion}' "
                    "using 'briefly', 'for short', or '(Abbr.)'."
                ),
                allowed_lanes=("metalinguistic",),
            )
        )
    elif _ROMAN_NUMERAL_RE.match(cleaned) and cleaned not in _ROMAN_REAL_WORDS:
        angles.append(
            ClueAngle(
                kind="metalinguistic",
                pivot=cleaned,
                senses_or_parts=("Roman numeral",),
                witness="roman-numeral",
                prompt_hint=f"Clue {cleaned} as a Roman numeral or metalinguistic symbol.",
                allowed_lanes=("metalinguistic",),
            )
        )

    is_foreign_only = (
        cleaned in _LANGUAGE_CUES
        and cleaned not in _COMMON_COMPOUND_WORDS
        and cleaned not in EXPANDED_SENSE_INDEX
        and cleaned not in _FALSE_FRIENDS
    )
    if (cleaned in _FILL_BLANK_ANCHORS or (3 <= len(cleaned) <= 4 and cleaned in word_set)) and not is_foreign_only:
        angles.append(
            ClueAngle(
                kind="fill-blank",
                pivot=cleaned,
                senses_or_parts=("___",),
                witness="collocation-anchor",
                prompt_hint=f"Clue {cleaned} using a familiar phrase with '___' replacing the answer.",
                allowed_lanes=("fill-blank",),
            )
        )

    return tuple(angles)


def board_angle_coverage(
    answers: Iterable[str | Mapping[str, object]],
    *,
    wordlist: Iterable[str] | None = None,
    extra_senses: Mapping[str, Sequence[str]] | None = None,
    languages: Iterable[str] = (),
) -> dict[str, object]:
    """Return a counts-only angle coverage report across a board's answers."""
    answer_list = [
        item.get("answer", "") if isinstance(item, Mapping) else item
        for item in answers
    ]
    total = len(answer_list)
    any_count = 0
    wordplay_count = 0
    by_kind: Counter[str] = Counter()
    total_angles_by_kind: Counter[str] = Counter()
    by_allowed_lane: Counter[str] = Counter()

    for ans in answer_list:
        found = find_angles(
            str(ans),
            wordlist=wordlist,
            extra_senses=extra_senses,
            languages=languages,
        )
        if found:
            any_count += 1
        if any("pun" in angle.allowed_lanes for angle in found):
            wordplay_count += 1
        seen_kinds: set[str] = set()
        seen_lanes: set[str] = set()
        for angle in found:
            total_angles_by_kind[angle.kind] += 1
            seen_kinds.add(angle.kind)
            seen_lanes.update(angle.allowed_lanes)
        for kind in seen_kinds:
            by_kind[kind] += 1
        for lane in seen_lanes:
            by_allowed_lane[lane] += 1

    return {
        "version": CLUE_ANGLES_VERSION,
        "totalEntries": total,
        "entriesWithAnyAngle": any_count,
        "entriesWithWordplayAngle": wordplay_count,
        "anyAngleRate": round(any_count / total, 4) if total else 0.0,
        "wordplayAngleRate": round(wordplay_count / total, 4) if total else 0.0,
        "byKind": dict(sorted(by_kind.items())),
        "totalAnglesByKind": dict(sorted(total_angles_by_kind.items())),
        "byAllowedLane": dict(sorted(by_allowed_lane.items())),
    }
