import { DataTypes, Model, Optional } from 'sequelize';
import sequelize from '../config/database';

interface RestaurantAttributes {
  id: string;
  name: string;
  slug: string;
  description?: string;
  cuisineType: string;
  coverImage?: string;
  logo?: string;
  rating?: number;
  reviewCount?: number;
  priceCategory: number;
  deliveryTimeMin: number;
  deliveryTimeMax: number;
  deliveryFee: number;
  minimumOrder: number;
  isOpen: boolean;
  isFeatured: boolean;
  address?: string;
  latitude?: number;
  longitude?: number;
}

interface RestaurantCreationAttributes extends Optional<RestaurantAttributes, 'id' | 'description' | 'coverImage' | 'logo' | 'rating' | 'reviewCount' | 'address' | 'latitude' | 'longitude'> {}

class Restaurant extends Model<RestaurantAttributes, RestaurantCreationAttributes> implements RestaurantAttributes {
  public id!: string;
  public name!: string;
  public slug!: string;
  public description?: string;
  public cuisineType!: string;
  public coverImage?: string;
  public logo?: string;
  public rating?: number;
  public reviewCount?: number;
  public priceCategory!: number;
  public deliveryTimeMin!: number;
  public deliveryTimeMax!: number;
  public deliveryFee!: number;
  public minimumOrder!: number;
  public isOpen!: boolean;
  public isFeatured!: boolean;
  public address?: string;
  public latitude?: number;
  public longitude?: number;
}

Restaurant.init(
  {
    id: {
      type: DataTypes.UUID,
      defaultValue: DataTypes.UUIDV4,
      primaryKey: true,
    },
    name: {
      type: DataTypes.STRING(255),
      allowNull: false,
    },
    slug: {
      type: DataTypes.STRING(255),
      allowNull: false,
      unique: true,
    },
    description: {
      type: DataTypes.TEXT,
      allowNull: true,
    },
    cuisineType: {
      type: DataTypes.STRING(100),
      allowNull: false,
      field: 'cuisine_type',
    },
    coverImage: {
      type: DataTypes.STRING(500),
      allowNull: true,
      field: 'cover_image',
    },
    logo: {
      type: DataTypes.STRING(500),
      allowNull: true,
    },
    rating: {
      type: DataTypes.DECIMAL(3, 2),
      allowNull: true,
    },
    reviewCount: {
      type: DataTypes.INTEGER,
      defaultValue: 0,
      field: 'review_count',
    },
    priceCategory: {
      type: DataTypes.INTEGER,
      defaultValue: 1,
      field: 'price_category',
    },
    deliveryTimeMin: {
      type: DataTypes.INTEGER,
      allowNull: false,
      field: 'delivery_time_min',
    },
    deliveryTimeMax: {
      type: DataTypes.INTEGER,
      allowNull: false,
      field: 'delivery_time_max',
    },
    deliveryFee: {
      type: DataTypes.DECIMAL(10, 2),
      allowNull: false,
      defaultValue: 0,
      field: 'delivery_fee',
    },
    minimumOrder: {
      type: DataTypes.DECIMAL(10, 2),
      allowNull: false,
      defaultValue: 0,
      field: 'minimum_order',
    },
    isOpen: {
      type: DataTypes.BOOLEAN,
      defaultValue: true,
      field: 'is_open',
    },
    isFeatured: {
      type: DataTypes.BOOLEAN,
      defaultValue: false,
      field: 'is_featured',
    },
    address: {
      type: DataTypes.STRING(500),
      allowNull: true,
    },
    latitude: {
      type: DataTypes.DECIMAL(10, 8),
      allowNull: true,
    },
    longitude: {
      type: DataTypes.DECIMAL(11, 8),
      allowNull: true,
    },
  },
  {
    sequelize,
    modelName: 'Restaurant',
    tableName: 'restaurants',
    timestamps: true,
    underscored: true,
  }
);

export default Restaurant;
