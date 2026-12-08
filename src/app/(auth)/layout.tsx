import { Logo } from "@/components/layout/logo";

/** Login and registration: no sidebar, header or bottom navigation. */
export default function AuthLayout({ children }: LayoutProps<"/">) {
  return (
    <main className="mx-auto flex min-h-dvh w-full max-w-md flex-col justify-center gap-8 px-4 py-10 sm:px-6">
      <div className="flex justify-center">
        <Logo />
      </div>
      {children}
    </main>
  );
}
