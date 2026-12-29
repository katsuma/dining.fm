import { Link, href } from "react-router";

const Header = () => {
  return (
    <header className="header-background w-full bg-no-repeat bg-top">
      <div className="flex justify-center py-8">
        <h1>
          <Link to={href("/")}>
            {/* Keep the ratio of the SVG: the space is reserved from these. */}
            <img src="/logo.svg" alt="dining.fm" width={176} height={43} />
          </Link>
        </h1>
      </div>
    </header>
  );
};

export default Header;
