const pillars = [
  {
    number: "01",
    title: "Discover",
    description: "Explore useful digital products and professional services in one focused marketplace.",
  },
  {
    number: "02",
    title: "Create",
    description: "Give independent creators a clear path to publish, present, and manage their offers.",
  },
  {
    number: "03",
    title: "Deliver",
    description: "Make every order traceable, with clear status and controlled digital delivery.",
  },
];

export default function App() {
  return (
    <main className="shell">
      <nav className="nav" aria-label="Main navigation">
        <a className="brand" href="/" aria-label="TREVYQO home">
          <span className="brand-mark">T</span>
          <span>TREVYQO</span>
        </a>
        <span className="nav-note">TECHNOLOGY / MARKETPLACE</span>
      </nav>

      <section className="hero">
        <p className="eyebrow">A PRODUCT-FIRST TECHNOLOGY ECOSYSTEM</p>
        <h1>Make digital work <span>matter.</span></h1>
        <p className="hero-copy">
          A focused marketplace connecting useful digital products, independent
          creators, and professional services.
        </p>
        <div className="status-line">
          <span className="status-dot" />
          Platform foundation in progress
        </div>
      </section>

      <section className="pillars" aria-label="Platform workflow">
        {pillars.map((pillar) => (
          <article className="pillar" key={pillar.number}>
            <span className="pillar-number">{pillar.number}</span>
            <h2>{pillar.title}</h2>
            <p>{pillar.description}</p>
          </article>
        ))}
      </section>

      <footer>
        <span>© {new Date().getFullYear()} TREVYQO TECHNOLOGY</span>
        <span>Built around real utility.</span>
      </footer>
    </main>
  );
}
