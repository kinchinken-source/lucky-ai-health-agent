import { useEffect, useRef, useState } from "react";
import {
  Fish,
  Bone,
  Feather,
  Circle,
  Shirt,
  Bed,
  Image,
  Mail,
  Coins,
  ShoppingBag,
} from "lucide-react";
import { api, ApiError } from "./api";
export type Product = {
  item_id: string;
  name: string;
  category: string;
  price: number;
  description: string;
  icon: string;
  repeatable: boolean;
  city_id: string | null;
  unlocked: boolean;
  owned: number;
  purchasable: boolean;
};
export type Shop = {
  scope: string;
  is_demo: boolean;
  balance: number;
  products: Product[];
  inventory: { item_id: string; quantity: number; acquired_at: string }[];
  purchases: {
    id: string;
    item_id: string;
    item_name: string;
    price: number;
    created_at: string;
  }[];
};
const categories: Record<string, string> = {
  all: "全部",
  food: "零食",
  toy: "玩具",
  clothing: "服装",
  furniture: "家具",
  decor: "装饰",
  souvenir: "城市纪念品",
};
function ProductArt({ icon }: { icon: string }) {
  const Icon =
    (
      {
        fish: Fish,
        bone: Bone,
        feather: Feather,
        ball: Circle,
        scarf: Shirt,
        bed: Bed,
        picture: Image,
        postcard: Mail,
      } as Record<string, typeof Fish>
    )[icon] || Mail;
  return (
    <div className={`product-art art-${icon}`}>
      <Icon size={46} strokeWidth={1.5} />
      <span className="art-spark">✦</span>
    </div>
  );
}
export default function ShopPage({ scope }: { scope: "real" | "demo" }) {
  const [shop, setShop] = useState<Shop | null>(null),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false);
  const [category, setCategory] = useState("all"),
    [view, setView] = useState("catalog");
  const key = `lucky.purchase.${scope}`;
  const [pending, setPending] = useState<{
    item_id: string;
    request_id: string;
  } | null>(() => {
    try {
      const p = JSON.parse(sessionStorage.getItem(key) || "null");
      return p &&
        typeof p.item_id === "string" &&
        typeof p.request_id === "string"
        ? p
        : null;
    } catch {
      return null;
    }
  });
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    let active = true;
    setError("");
    api<Shop>(`/shop?scope=${scope}`)
      .then((s) => {
        if (active) setShop(s);
      })
      .catch((e) => {
        if (active) setError(e.message);
      });
    return () => {
      active = false;
    };
  }, [scope]);
  useEffect(() => {
    if (pending && shop && dialog.current && !dialog.current.open)
      dialog.current.showModal();
  }, [pending, shop]);
  function cancel() {
    if (busy) return;
    dialog.current?.close();
    setPending(null);
    sessionStorage.removeItem(key);
  }
  function choose(p: Product) {
    const request = { item_id: p.item_id, request_id: crypto.randomUUID() };
    sessionStorage.setItem(key, JSON.stringify(request));
    setPending(request);
    setError("");
    setNotice("");
  }
  async function purchase() {
    if (!pending || busy) return;
    setBusy(true);
    setError("");
    try {
      const r = await api<{
        purchase_id: string;
        replayed: boolean;
        shop: Shop;
      }>(`/shop/purchases?scope=${scope}`, {
        method: "POST",
        body: JSON.stringify(pending),
      });
      setShop(r.shop);
      setNotice(
        r.replayed
          ? "这次购买已经成功，未重复扣币。"
          : "购买成功，物品已放进背包。",
      );
      dialog.current?.close();
      setPending(null);
      sessionStorage.removeItem(key);
    } catch (e) {
      setError(e instanceof Error ? e.message : "购买失败，请重试。");
    } finally {
      setBusy(false);
    }
  }
  const selected = shop?.products.find((p) => p.item_id === pending?.item_id);
  return (
    <div className="commerce-page" aria-label="幸运小铺">
      <div className="shop-heading">
        <div>
          <p className="eyebrow">LITTLE THINGS, BIG JOY</p>
          <h2>幸运小铺</h2>
          <p>用日常积攒的小金币，收藏一些喜欢的东西。</p>
        </div>
        <div className="wallet">
          <Coins size={20} />
          {scope === "demo" ? "演示金币" : "金币余额"}
          <strong data-testid="shop-balance">{shop?.balance ?? "—"}</strong>
        </div>
      </div>
      {notice && (
        <p role="status" className="game-notice">
          {notice}
        </p>
      )}
      {error && !pending && (
        <div role="alert" className="alert">
          {error}
          <button
            onClick={() => {
              setError("");
              void api<Shop>(`/shop?scope=${scope}`)
                .then(setShop)
                .catch((e) => setError(e.message));
            }}
          >
            重新加载
          </button>
        </div>
      )}
      <nav className="subnav" aria-label="商城子栏目">
        {[
          ["catalog", "商品目录"],
          ["inventory", "我的背包"],
          ["collection", "收藏图鉴"],
        ].map(([id, label]) => (
          <button
            key={id}
            className={view === id ? "selected" : ""}
            onClick={() => setView(id)}
          >
            {label}
          </button>
        ))}
      </nav>
      {!shop && !error && <p role="status">正在整理货架…</p>}
      {shop && (
        <>
          {view === "catalog" && (
            <>
              <div className="category-filter" aria-label="商品分类">
                {Object.entries(categories).map(([id, label]) => (
                  <button
                    key={id}
                    className={category === id ? "selected" : ""}
                    onClick={() => setCategory(id)}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <div className="product-grid">
                {shop.products
                  .filter((p) => category === "all" || p.category === category)
                  .map((p) => (
                    <article
                      key={p.item_id}
                      className="product-card"
                      data-testid={`product-${p.item_id}`}
                    >
                      <ProductArt icon={p.icon} />
                      <div className="product-copy">
                        <span className="muted">
                          {categories[p.category]} ·{" "}
                          {p.repeatable ? "可重复收藏" : "限收藏一份"}
                        </span>
                        <h3>{p.name}</h3>
                        <p>{p.description}</p>
                        <div className="product-buy">
                          <b>
                            <Coins size={15} /> {p.price}
                          </b>
                          <button
                            className="primary"
                            disabled={!p.purchasable || !!pending}
                            onClick={() => choose(p)}
                            aria-label={`购买${p.name}`}
                          >
                            {!p.unlocked
                              ? "抵达城市后解锁"
                              : p.owned && !p.repeatable
                                ? "已收藏"
                                : !p.purchasable
                                  ? "先创建伙伴"
                                  : "购买"}
                          </button>
                        </div>
                        {p.owned > 0 && <small>背包中已有 {p.owned} 份</small>}
                      </div>
                    </article>
                  ))}
              </div>
            </>
          )}
          {view === "inventory" && (
            <section className="card">
              <h2>
                <ShoppingBag size={20} /> 我的背包
              </h2>
              <p className="muted">物品仅作收藏，暂不支持使用、穿戴或摆放。</p>
              {!shop.inventory.length ? (
                <p>背包还是空的，去小铺看看吧。</p>
              ) : (
                <div className="inventory-grid">
                  {shop.inventory.map((i) => {
                    const p = shop.products.find(
                      (p) => p.item_id === i.item_id,
                    );
                    return (
                      <article className="inventory-item" key={i.item_id}>
                        <ProductArt icon={p?.icon || "postcard"} />
                        <b>{p?.name || i.item_id}</b>
                        <span>数量 {i.quantity}</span>
                      </article>
                    );
                  })}
                </div>
              )}
              <h3>最近购买记录</h3>
              {shop.purchases.length ? (
                <ul className="purchase-list">
                  {shop.purchases.map((p) => (
                    <li key={p.id}>
                      <span>
                        {p.item_name}
                        <small>
                          {new Date(p.created_at).toLocaleString("zh-CN")}
                        </small>
                      </span>
                      <b>−{p.price} 金币</b>
                    </li>
                  ))}
                </ul>
              ) : (
                <p>还没有购买记录。</p>
              )}
            </section>
          )}
          {view === "collection" && (
            <section className="card">
              <h2>
                收藏图鉴 · {shop.products.filter((p) => p.owned > 0).length} /{" "}
                {shop.products.length}
              </h2>
              <div className="inventory-grid">
                {shop.products.map((p) => (
                  <article
                    key={p.item_id}
                    className={`inventory-item ${p.owned ? "collected" : "uncollected"}`}
                  >
                    <ProductArt icon={p.icon} />
                    <b>{p.name}</b>
                    <span>
                      {p.owned
                        ? "已收藏"
                        : p.unlocked
                          ? "待收藏"
                          : "城市未解锁"}
                    </span>
                  </article>
                ))}
              </div>
            </section>
          )}
        </>
      )}
      <dialog
        ref={dialog}
        aria-labelledby="purchase-title"
        onCancel={(e) => {
          e.preventDefault();
          cancel();
        }}
        className="purchase-dialog"
      >
        <h2 id="purchase-title">确认购买</h2>
        <p>
          {selected?.name || pending?.item_id} · {selected?.price ?? "—"} 金币 /
          1 份
        </p>
        <p className="muted">
          购买后加入背包，不会直接改变宠物外观。重试同一请求不会重复扣币。
        </p>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog-actions">
          <button disabled={busy} onClick={cancel}>
            取消
          </button>
          <button
            className="primary"
            disabled={busy || !selected}
            onClick={() => void purchase()}
          >
            {busy ? "正在购买…" : "确认购买"}
          </button>
        </div>
      </dialog>
    </div>
  );
}
