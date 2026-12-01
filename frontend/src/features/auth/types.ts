export type AuthUser = {
  id: number;
  email: string;
  full_name: string | null;
  onboarded: boolean;
};

export type AuthResponse = { token: string; user: AuthUser };
