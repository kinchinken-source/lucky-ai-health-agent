export default function PetArt({
  species = "dog",
  stage = "baby",
}: {
  species?: "cat" | "dog";
  stage?: "baby" | "youth" | "adult";
}) {
  return (
    <svg
      viewBox="0 0 320 260"
      role="img"
      aria-label={`${species === "cat" ? "猫咪" : "小狗"}伙伴 · ${{ baby: "幼崽", youth: "少年", adult: "成年" }[stage]}形象`}
    >
      <ellipse cx="166" cy="235" rx="90" ry="12" fill="#b7cbaa" opacity=".5" />
      <g
        transform={
          stage === "baby"
            ? "translate(24 36) scale(.85)"
            : stage === "youth"
              ? "translate(8 12) scale(.95)"
              : undefined
        }
      >
        <path
          d="M223 197Q281 173 263 145Q244 135 243 166"
          fill="none"
          stroke="#ca9563"
          strokeWidth="20"
          strokeLinecap="round"
        />
        <path d="M111 151Q99 185 112 227H215Q228 184 211 150Z" fill="#e6bb8d" />
        <ellipse cx="164" cy="190" rx="35" ry="39" fill="#fff0d7" />
        {species === "cat" ? (
          <>
            <path d="M92 88L91 25L142 64M184 63L234 24L232 97" fill="#ca9563" />
            <path
              d="M103 69L102 44L125 66M204 68L223 44L222 76"
              fill="#efb7a0"
            />
          </>
        ) : (
          <>
            <path
              d="M114 66Q65 51 65 105Q63 150 95 139L123 92"
              fill="#ac784c"
            />
            <path
              d="M203 66Q253 51 257 104Q260 150 229 141L199 93"
              fill="#ac784c"
            />
          </>
        )}
        <rect x="91" y="57" width="146" height="115" rx="55" fill="#e6bb8d" />
        <path
          d="M143 61Q154 86 142 114Q117 148 144 166H188Q209 142 182 114Q171 87 183 60"
          fill="#fff0d7"
        />
        <ellipse cx="126" cy="112" rx="6" ry="8" fill="#354238" />
        <ellipse cx="200" cy="112" rx="6" ry="8" fill="#354238" />
        <path
          d="M153 130Q164 124 175 130Q171 141 164 142Q157 140 153 130"
          fill="#354238"
        />
        <path
          d="M164 140V147M151 148Q164 159 178 148"
          fill="none"
          stroke="#354238"
          strokeWidth="3"
          strokeLinecap="round"
        />
        <ellipse cx="115" cy="133" rx="10" ry="5" fill="#e3a288" />
        <ellipse cx="212" cy="133" rx="10" ry="5" fill="#e3a288" />
        <path
          d="M114 169Q164 189 215 169"
          fill="none"
          stroke="#326d55"
          strokeWidth="12"
        />
        <circle cx="164" cy="181" r="9" fill="#efcb68" />
        <path d="M160 181h8M164 177v8" stroke="#927345" strokeWidth="2" />
        <rect x="107" y="215" width="40" height="20" rx="10" fill="#d8a676" />
        <rect x="185" y="215" width="40" height="20" rx="10" fill="#d8a676" />
        {stage === "youth" && (
          <path
            d="M142 170L166 188L188 170L180 202L164 192L148 202Z"
            fill="#739d79"
          />
        )}
        {stage === "adult" && (
          <>
            <path
              d="M136 171L164 182L191 171L181 205L164 194L145 205Z"
              fill="#326d55"
            />
            <path
              d="M152 53L146 36L161 44L171 27L178 44L192 36L185 53Z"
              fill="#efcb68"
            />
          </>
        )}
      </g>
    </svg>
  );
}
